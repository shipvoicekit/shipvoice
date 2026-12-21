"""X through ShipVoice's social capability, against X's API stood in for on
a requests session."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
import requests
from requests.adapters import BaseAdapter
from shipvoice_integrations.x import SOCIAL, XRefused, plugin, signature
from shipvoice_sdk.integrations import Social, SocialAccount
from shipvoice_sdk.integrations.testing import load_integration

TOKEN = "account-token"


class X(BaseAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.posted: list[dict[str, Any]] = []

    def send(self, request: requests.PreparedRequest, **_: Any) -> requests.Response:
        answer = requests.Response()
        answer.headers["content-type"] = "application/json"
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            answer.status_code = 401
            answer._content = json.dumps(
                {"title": "Unauthorized", "detail": "Unauthorized"}
            ).encode()
            return answer
        body = json.loads(request.body or b"{}")
        if "/2/tweets" in str(request.url) and request.method == "POST":
            self.posted.append(body)
            answer.status_code = 201
            answer._content = json.dumps(
                {"data": {"id": "1001", "text": body["text"]}}
            ).encode()
            return answer
        answer.status_code = 404
        answer._content = b"{}"
        return answer

    def close(self) -> None:
        return None


def _session(x: X) -> requests.Session:
    made = requests.Session()
    made.mount("https://", x)
    return made


def test_the_plugin_loads_as_a_social_network():
    assert load_integration("x") is plugin
    assert isinstance(plugin.social, Social)
    assert isinstance(SOCIAL.account(access_token=TOKEN), SocialAccount)


def test_the_account_posts_and_replies_with_its_own_token():
    x = X()
    account = SOCIAL.account(access_token=TOKEN, session=_session(x))
    assert asyncio.run(account.post("Hello")) == "1001"
    assert asyncio.run(account.reply("Thanks", "999")) == "1001"
    assert x.posted[1]["reply"] == {"in_reply_to_tweet_id": "999"}


def test_a_refusal_carries_xs_status_and_words():
    account = SOCIAL.account(access_token="stale", session=_session(X()))
    with pytest.raises(XRefused) as refused:
        asyncio.run(account.post("Hello"))
    assert refused.value.status == 401 and "Unauthorized" in str(refused.value)


def test_only_an_event_signed_with_the_apps_secret_is_verified():
    body = b'{"for_user_id":"1"}'
    good = {"X-Twitter-Webhooks-Signature-Oauth2": signature("secret", body)}
    assert SOCIAL.verified("secret", body, good)
    assert not SOCIAL.verified("other", body, good)
    assert not SOCIAL.verified("", body, good)


def test_the_crc_check_is_answered_only_for_a_token_of_xs_shape():
    token = "a" * 48
    assert SOCIAL.challenge("secret", token) == {
        "response_token": signature("secret", token.encode())
    }
    assert SOCIAL.challenge("secret", "short") is None
