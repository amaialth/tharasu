"""The Settings dropdown must only offer Google model ids that exist (a made-up id fails every analysis with 404 NOT_FOUND)."""

from backend.settings_manager import PROVIDERS_INFO
from backend.stats_callback import MODEL_COSTS
from tradingagents.llm_clients.model_catalog import MODEL_OPTIONS

# Ids that Google's ListModels did not return for a live key on 2026-12-16
KNOWN_BAD = {"gemini-3-pro", "gemini-3.1-pro", "gemini-2-flash"}


def test_dropdown_offers_only_catalog_ids():
    catalog = {v for kind in MODEL_OPTIONS["google"].values() for _, v in kind}
    for kind in ("models_deep", "models_quick"):
        for m in PROVIDERS_INFO["google"][kind]:
            assert m in catalog, f"{m} is not in the Google model catalog"
            assert m not in KNOWN_BAD


def test_every_offered_google_model_has_a_cost_entry():
    for kind in ("models_deep", "models_quick"):
        for m in PROVIDERS_INFO["google"][kind]:
            assert m in MODEL_COSTS, f"no cost entry for {m}: its analyses would show no cost"


def test_the_bad_ids_are_gone_from_the_cost_table():
    assert not KNOWN_BAD & set(MODEL_COSTS)
