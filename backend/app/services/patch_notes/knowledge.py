"""Registry shared by release ingestion, community indexing and the UI."""
from app.services.patch_notes.knowledge_catalog import CATALOG, Profile, load_profiles

PROFILES = load_profiles(CATALOG)
