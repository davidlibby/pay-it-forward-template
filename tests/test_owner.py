"""Owner settings: anyone can run their own copy by changing config.yaml `owner`."""

from pif import drafter
from pif.config import Config, OwnerCfg, PROMPTS_DIR, prompt
from tests.test_phase3 import GOOD_BODY, URL, good, jordan

PAT = OwnerCfg(name="Pat Lee", sign_off="Pat", company="Acme Design", about="founder of Acme Design, a branding studio")


def test_sign_off_follows_owner():
    pat_body = GOOD_BODY.replace("\n\nAlex", "\n\nPat")
    assert drafter.lint(good(body=pat_body), URL, False, jordan(), [], sign_off="Pat") == []
    errs = drafter.lint(good(), URL, False, jordan(), [], sign_off="Pat")
    assert any("end with 'Pat'" in e for e in errs), errs


def test_owner_company_is_never_pitched():
    pitch = GOOD_BODY.replace("funded them.", "funded them. Acme Design can help.")
    errs = drafter.lint(good(body=pitch), URL, False, jordan(), [], sign_off="Alex", company="Acme Design")
    assert any("acme design can" in e for e in errs), errs


def test_prompts_use_owner_and_leave_no_tokens():
    for f in PROMPTS_DIR.glob("*.md"):
        text = prompt(f.stem, PAT)
        assert "{owner_" not in text, f.name
        assert "Alex" not in text and "Acme Studio" not in text, f.name
    assert "Pat Lee, founder of Acme Design" in prompt("draft", PAT)
    assert 'End with "Pat" on its own line' in prompt("draft", PAT)


def test_first_name_is_default_sign_off_and_about_is_optional():
    bare = OwnerCfg(name="Sam Rivera")
    assert bare.first == "Sam"
    text = prompt("score", bare)
    assert "Sam Rivera forwarding" in text and " is ." not in text


def test_shipped_config_has_an_owner():
    assert Config().owner.name  # default placeholder keeps the code runnable
