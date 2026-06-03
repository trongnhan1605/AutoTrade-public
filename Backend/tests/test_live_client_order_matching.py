from application.live_trade.client_order_matching import find_bot_by_client_order_id
from models.entities import BotInstance


def test_match_bot_from_client_order_id_is_case_insensitive():
    bot = BotInstance(
        bot_id="ed7f2852-0000-4000-9000-000000000000",
        account_id="account-1",
        strategy_key="TEST_STRATEGY",
    )

    assert find_bot_by_client_order_id("tped7f2852929be246ea", [bot]).bot_id == bot.bot_id
    assert find_bot_by_client_order_id("sled7f2852929be994dc", [bot]).bot_id == bot.bot_id
