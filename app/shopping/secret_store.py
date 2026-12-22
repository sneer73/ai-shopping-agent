import json

from google.cloud import secretmanager

from app.shopping.oauth_config import get_secret_manager_project


class GoogleSecretStore:
    """Stores OAuth credential JSON as a versioned Google Secret Manager secret."""

    def __init__(self) -> None:
        self.client = secretmanager.SecretManagerServiceClient()
        self.project = get_secret_manager_project()

    def put(self, name: str, value: dict) -> str:
        parent = f"projects/{self.project}"
        secret_id = f"shopping-gmail-{name}"
        secret_name = f"{parent}/secrets/{secret_id}"
        try:
            self.client.get_secret(request={"name": secret_name})
        except Exception as exc:
            # Create only when the secret does not exist. Re-raise other API failures.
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
