from pathlib import Path

import pytest

from advisor.costs import load_models
from advisor.quotes import QuoteStore
from advisor.tools import Toolbox

PRICING = Path(__file__).parent / "pricing.json"  # made-up models, so real price changes don't break tests


@pytest.fixture
def models():
    return load_models(PRICING)


@pytest.fixture
def quotes(tmp_path):
    return QuoteStore(tmp_path / "quotes.db")


@pytest.fixture
def toolbox(models, quotes):
    return Toolbox(models, quotes)
