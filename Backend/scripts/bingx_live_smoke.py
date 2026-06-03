from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from pathlib import Path
import sys
from typing import Optional

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from repositories.bingx_account_repository import BingXAccountRepository
from services.bingx_standard_futures_client import BingXStandardFuturesClient
from utils.credential_crypto import decrypt_credential
from utils.time_utils import hcm_naive_to_utc_timestamp_ms, hcm_now_naive


def _build_client(account) -> BingXStandardFuturesClient:
    return BingXStandardFuturesClient(
        api_key=decrypt_credential(account.api_key),
        api_secret=decrypt_credential(account.api_secret),
        demo=bool(account.is_testnet),
    )


def _resolve_account(account_id: Optional[str]):
    repo = BingXAccountRepository()
    if account_id:
        account = repo.get_by_account_id(account_id)
        if not account:
            raise RuntimeError(f'Account not found: {account_id}')
        return account

    accounts = repo.get_active_accounts()
    if not accounts:
        raise RuntimeError('No active BingX managed accounts found')
    if len(accounts) > 1:
        raise RuntimeError('Multiple active accounts found. Please pass --account-id explicitly.')
    return accounts[0]


def _print_accounts() -> int:
    repo = BingXAccountRepository()
    accounts = repo.get_all_accounts()
    if not accounts:
        print('No managed BingX accounts found.')
        return 0

    for account in accounts:
        print({
            'account_id': account.account_id,
            'account_name': account.account_name,
            'is_active': bool(account.is_active),
            'is_testnet': bool(account.is_testnet),
            'allocated_capital_usd': float(account.allocated_capital_usd or 0.0),
            'notes': account.notes,
        })
    return 0


def _run_public_klines(symbol: str, interval: str, limit: int) -> int:
    client = BingXStandardFuturesClient(api_key='', api_secret='')
    now = hcm_now_naive()
    delta_map = {
        '15m': timedelta(minutes=15),
        '1h': timedelta(hours=1),
        '4h': timedelta(hours=4),
        '1d': timedelta(days=1),
    }
    delta = delta_map.get(interval, timedelta(hours=1))
    start_time = now - (delta * max(limit + 5, 20))
    rows = client.fetch_klines(
        symbol=symbol,
        interval=interval,
        start_ms=hcm_naive_to_utc_timestamp_ms(start_time),
        end_ms=hcm_naive_to_utc_timestamp_ms(now),
        limit=limit,
    )
    print({'symbol': symbol, 'interval': interval, 'rows': len(rows)})
    for row in rows[-min(len(rows), 5):]:
        print(row)
    return 0


def _run_balance(account_id: Optional[str]) -> int:
    account = _resolve_account(account_id)
    client = _build_client(account)
    balance = client.get_account_balance('USDT')
    print({
        'account_id': account.account_id,
        'account_name': account.account_name,
        'balance': balance,
    })
    return 0


def _run_place_limit(
    account_id: Optional[str],
    symbol: str,
    side: str,
    price: float,
    quantity: float,
    confirm_live: bool,
) -> int:
    if not confirm_live:
        raise RuntimeError('Refusing to place a live order without --confirm-live-order')

    account = _resolve_account(account_id)
    client = _build_client(account)
    position_side = 'LONG' if side.upper() == 'BUY' else 'SHORT'
    result = client.place_limit_order(
        symbol=symbol,
        side=side.upper(),
        price=price,
        quantity=quantity,
        client_order_id=f'SMOKE{int(datetime.utcnow().timestamp())}',
        position_side=position_side,
    )
    print({'placed_order': result})
    return 0


def _run_cancel_order(account_id: Optional[str], symbol: str, order_id: int) -> int:
    account = _resolve_account(account_id)
    client = _build_client(account)
    result = client.cancel_order(symbol=symbol, order_id=order_id)
    print({'cancel_result': result})
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='Step-by-step BingX live smoke test helper')
    subparsers = parser.add_subparsers(dest='command', required=True)

    subparsers.add_parser('list-accounts', help='List managed BingX accounts stored in DB')

    klines_parser = subparsers.add_parser('public-klines', help='Fetch public BingX klines')
    klines_parser.add_argument('--symbol', default='BTCUSDT')
    klines_parser.add_argument('--interval', default='4h')
    klines_parser.add_argument('--limit', type=int, default=10)

    balance_parser = subparsers.add_parser('balance', help='Fetch signed USDT balance for a managed account')
    balance_parser.add_argument('--account-id')

    place_parser = subparsers.add_parser('place-limit', help='Place a real BingX limit order')
    place_parser.add_argument('--account-id')
    place_parser.add_argument('--symbol', default='BTCUSDT')
    place_parser.add_argument('--side', choices=['BUY', 'SELL'], required=True)
    place_parser.add_argument('--price', type=float, required=True)
    place_parser.add_argument('--quantity', type=float, required=True)
    place_parser.add_argument('--confirm-live-order', action='store_true')

    cancel_parser = subparsers.add_parser('cancel-order', help='Cancel a real BingX order by order id')
    cancel_parser.add_argument('--account-id')
    cancel_parser.add_argument('--symbol', default='BTCUSDT')
    cancel_parser.add_argument('--order-id', type=int, required=True)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == 'list-accounts':
        return _print_accounts()
    if args.command == 'public-klines':
        return _run_public_klines(args.symbol, args.interval, args.limit)
    if args.command == 'balance':
        return _run_balance(args.account_id)
    if args.command == 'place-limit':
        return _run_place_limit(
            args.account_id,
            args.symbol,
            args.side,
            args.price,
            args.quantity,
            args.confirm_live_order,
        )
    if args.command == 'cancel-order':
        return _run_cancel_order(args.account_id, args.symbol, args.order_id)
    raise RuntimeError(f'Unsupported command: {args.command}')


if __name__ == '__main__':
    raise SystemExit(main())
