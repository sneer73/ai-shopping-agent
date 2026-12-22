import json
import os

from google.cloud import secretmanager
from google.oauth2 import service_account


class GoogleSecretStore:
    """Stores OAuth credential JSON as a versioned Google Secret Manager secret."""

    def __init__(self) -> None:
        raw_credentials = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
        if not raw_credentials:
            raise RuntimeError(
                "GOOGLE_SERVICE_ACCOUNT_JSON must contain the service-account JSON "
                "used to access Google Secret Manager"
            )
        try:
            info = json.loads(raw_credentials)
        except json.JSONDecodeError as exc:
            raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON") from exc

        credentials = service_account.Credentials.from_service_account_info(
            info,
            scopes=["https://www.googleapis.com/auth/cloud-platform"],
        )
        self.client = secretmanager.SecretManagerServiceClient(credentials=credentials)
        self.project = os.getenv("GOOGLE_CLOUD_PROJECT", "").strip()
        if not self.project:
            raise RuntimeError("GOOGLE_CLOUD_PROJECT must be configured")

    def put(self, name: str, value: dict) -> str:
        parent = f"projects/{self.project}"
        secret_id = f"shopping-gmail-{name}"
        secret_name = f"{parent}/secrets/{secret_id}"
        try:
            self.client.get_secret(request={"name": secret_name})
        except Exception as exc:
            from google.api_core.exceptions import NotFound

            if not isinstance(exc, NotFound):
                raise
            self.client.create_secret(
                request={
                    "parent": parent,
                    "secret_id": secret_id,
                    "secret": {"replication": {"automatic": {}}},
                }
            )
        version = self.client.add_secret_version(
            request={
                "parent": secret_name,
                "payload": {"data": json.dumps(value).encode("utf-8")},
            }
        )
        return version.name

    def delete(self, version_name: str) -> None:
        # Revocation/deletion is handled by a dedicated disconnect workflow.
        # This method intentionally disables a specific version rather than deleting
        # the whole secret and potentially affecting a newer OAuth grant.
        self.client.destroy_secret_version(request={"name": version_name})
