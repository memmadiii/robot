import json
import time
import requests
from decimal import Decimal
from web3 import Web3
from utils.telegram_bot import TelegramBotController

with open("settings.json", "r", encoding="utf-8") as f:
    settings = json.load(f)

wallets = settings["wallets"]
networks = settings["networks"]
tokens = settings.get("tokens", [])
threshold_usd = settings.get("min_token_value_usd", 1)
native_threshold_usd = settings.get("min_native_token_usd", 2)
cmc_api_key = settings.get("cmc_api_key", "")

bot = TelegramBotController(settings.get("telegram", {}))
bot.send_message("ربات فعال شد.")

def get_token_price(coingecko_id, cmc_id=None):
    if coingecko_id:
        try:
            url = f"https://api.coingecko.com/api/v3/simple/price?ids={coingecko_id}&vs_currencies=usd"
            res = requests.get(url)
            data = res.json()
            return data[coingecko_id]["usd"]
        except:
            pass
    if cmc_id and cmc_api_key:
        try:
            url = "https://pro-api.coinmarketcap.com/v1/cryptocurrency/quotes/latest"
            headers = {"X-CMC_PRO_API_KEY": cmc_api_key}
            params = {"id": cmc_id, "convert": "USD"}
            res = requests.get(url, headers=headers, params=params)
            data = res.json()
            return data["data"][str(cmc_id)]["quote"]["USD"]["price"]
        except:
            pass
    return None

def should_ignore_price(symbol):
    return symbol.lower() == "lxp"

def get_working_rpc(rpcs):
    for url in rpcs:
        try:
            web3 = Web3(Web3.HTTPProvider(url))
            if web3.is_connected():
                return web3
        except:
            continue
    return None

def sign_and_send_transaction(web3, tx, private_key):
    try:
        signed_tx = web3.eth.account.sign_transaction(tx, private_key)
        tx_hash = web3.eth.send_raw_transaction(signed_tx.raw_transaction)
        return tx_hash.hex()
    except Exception as e:
        return f"خطا در ارسال تراکنش: {e}"

def send_native_transaction(web3, wallet, destination, chain_id):
    gas = 21000
    gas_price = int(web3.eth.gas_price * 2)
    balance = web3.eth.get_balance(wallet["from_address"])
    total_fee = gas * gas_price

    if balance <= total_fee:
        return "موجودی برای پرداخت کارمزد کافی نیست."

    tx = {
        'to': destination,
        'value': balance - total_fee,
        'gas': gas,
        'gasPrice': gas_price,
        'nonce': web3.eth.get_transaction_count(wallet["from_address"]),
        'chainId': chain_id
    }

    private_key = wallet["private_key"]
    return sign_and_send_transaction(web3, tx, private_key)

def check_wallet(wallet_obj):
    for net in networks:
        name = net["name"]
        symbol = net["symbol"]
        rpcs = net["rpcs"]
        chain_id = net["chain_id"]
        coingecko_id = net.get("coingecko_id")
        cmc_id = net.get("cmc_id")

        web3 = get_working_rpc(rpcs)
        if not web3:
            bot.send_message(f"{name}: اتصال RPC ناموفق")
            continue

        from_addr = wallet_obj["from_address"]
        dest_addr = wallet_obj["destination"]

        balance = web3.eth.get_balance(from_addr)
        price = get_token_price(coingecko_id, cmc_id)

        if price:
            eth_amount = web3.from_wei(balance, "ether")
            usd_value = float(eth_amount) * price
            bot.send_message(f"{name}: {eth_amount:.6f} {symbol.upper()} ≈ ${usd_value:.2f}")
            if usd_value >= native_threshold_usd:
                result = send_native_transaction(web3, wallet_obj, dest_addr, chain_id)
                bot.send_message(f"{name}: {result}")
        else:
            bot.send_message(f"{name}: دریافت قیمت {symbol} ناموفق بود.")

        for token in tokens:
            if token["network"] != name:
                continue

            token_addr = Web3.to_checksum_address(token["address"])
            token_contract = web3.eth.contract(address=token_addr, abi=[{
                "constant": True,
                "inputs": [{"name": "owner", "type": "address"}],
                "name": "balanceOf",
                "outputs": [{"name": "", "type": "uint256"}],
                "type": "function"
            }])

            try:
                token_balance = token_contract.functions.balanceOf(from_addr).call()
                decimals = token["decimals"]
                symbol = token["symbol"]
                cg_id = token.get("coingecko_id")
                cmc_id = token.get("cmc_id")

                value = token_balance / (10 ** decimals)
                price = get_token_price(cg_id, cmc_id)

                if price:
                    usd = value * price
                    if symbol.upper() == "LXP" and token.get("watch_locked", False):
                        bot.send_message(f"{name}: بررسی LXP - مقدار: {value:.4f} ≈ ${usd:.2f}")
                    if should_ignore_price(symbol) or usd >= threshold_usd:
                        bot.send_message(f"{name}: {symbol} آماده ارسال ≈ ${usd:.2f}")
                    else:
                        bot.send_message(f"{name}: {symbol} زیر حد 1 دلار ≈ ${usd:.2f}")
                else:
                    if should_ignore_price(symbol):
                        bot.send_message(f"{name}: ارسال LXP بدون بررسی قیمت.")
                    else:
                        bot.send_message(f"{name}: قیمت {symbol} یافت نشد.")
            except Exception as e:
                bot.send_message(f"{name}: خطا در بررسی {symbol}: {str(e)}")

def main():
    while True:
        for wallet in wallets:
            check_wallet(wallet)
        time.sleep(settings.get("check_interval_seconds", 20))

if __name__ == "__main__":
    main()