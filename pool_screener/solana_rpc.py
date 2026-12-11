"""Solana mainnet JSON-RPC grounding (stdlib only, best-effort).

CoinGecko tells us what the market looks like; Solana RPC lets us verify
that the pool account and the base-token mint actually exist on-chain,
who owns the pool account (the DEX program), and what the mint supply is.
If the RPC is unreachable the screener still works — verification is
reported as unavailable rather than faked.
"""
from __future__ import annotations

import json
import os
import urllib.request

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"


class SolanaRPC:
    def __init__(self, url: str | None = None, timeout: int = 15):
        self.url = url or os.environ.get("SOLANA_RPC_URL", DEFAULT_RPC)
        self.timeout = timeout

    def call(self, method: str, params: list):
        body = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        ).encode()
        req = urllib.request.Request(
            self.url, data=body, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            payload = json.load(resp)
        if "error" in payload:
            raise RuntimeError(f"Solana RPC {method}: {payload['error']}")
        return payload.get("result")

    def chain_state(self) -> dict:
        try:
            return {
                "health": self.call("getHealth", []),
                "slot": self.call("getSlot", []),
                "block_height": self.call("getBlockHeight", []),
                "rpc": self.url,
            }
        except Exception as e:  # best-effort panel
            return {"health": "unavailable", "error": str(e), "rpc": self.url}

    def verify_pool(self, pool_address: str, base_mint: str | None) -> dict:
        """On-chain existence check for a screened pool + its base mint."""
        out: dict = {"pool_address": pool_address, "verified": False}
        try:
            info = self.call(
                "getAccountInfo", [pool_address, {"encoding": "base64"}]
            )
            value = (info or {}).get("value")
            out["slot"] = (info or {}).get("context", {}).get("slot")
            if not value:
                out["note"] = "pool account not found on-chain"
                return out
            out.update(
                verified=True,
                pool_owner_program=value.get("owner"),
                pool_lamports=value.get("lamports"),
                pool_account_bytes=value.get("space"),
            )
            if base_mint:
                supply = self.call("getTokenSupply", [base_mint])
                val = (supply or {}).get("value") or {}
                out["base_mint"] = base_mint
                out["base_mint_supply_ui"] = val.get("uiAmountString")
                out["base_mint_decimals"] = val.get("decimals")
            return out
        except Exception as e:
            out["note"] = f"RPC verification unavailable: {e}"
            return out
