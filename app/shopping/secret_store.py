import json
import os

from google.cloud import secretmanager
from google.oauth2 import service_account


class GoogleSecretStore:
    """Stores the single-user Gmail OAuth credentials in a pre-created secret."""

    SECRET_ID = "shopping-agent-gmail-oauth"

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

    @property
    def secret_name(self) -> str:
        return f"projects/{self.project}/secrets/{self.SECRET_ID}"

    def put(self, value: dict) -> str:
        """Append a credential version to the secret created during setup."""
        version = self.client.add_secret_version(
            request={
                "parent": self.secret_name,
                "payload": {"data": json.dumps(value).encode("utf-8")},
            }
        )
        return version.name

    def get(self, version_name: str) -> dict:
        """Read and decode one stored credential version."""
        response = self.client.access_secret_version(request={"name": version_name})
        return json.loads(response.payload.data.decode("utf-8"))

    def delete(self, version_name: str) -> None:
        # Revocation/deletion is handled by a dedicated disconnect workflow.
        # This method intentionally destroys only a specific version.
        self.client.destroy_secret_version(request={"name": version_name})
