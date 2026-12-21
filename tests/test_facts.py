"""Otisk faktů bloku (facts.sha): na něj se váže komentář jazykového modelu v portálu."""
from facts import Facts, facts_sha


def _block(ili="23,3"):
    f = Facts()
    f.val("ili_now", 23.3, ili, ili.replace(",", "."))
    f.fact("ili", "value", "ILI {ili_now}.", "ILI {ili_now}.", required=True)
    f.say("Nemocnost ILI {ili_now}.", "ILI rate {ili_now}.", ["ili"])
    return f.block()


def test_block_carries_sha_of_its_facts():
    b = _block()
    assert b["facts"]["sha"] == facts_sha(b["facts"])
    assert len(b["facts"]["sha"]) == 16


def test_sha_changes_with_values_not_with_wording_of_template():
    a, b = _block(), _block("24,0")
    assert a["facts"]["sha"] != b["facts"]["sha"]
    c = _block()
    c["comment"]["cs"] = "jinak napsaná šablona"
    assert facts_sha(c["facts"]) == a["facts"]["sha"]


def test_sha_ignores_key_order_and_itself():
    b = _block()["facts"]
    shuffled = {"required": b["required"], "sha": "x", "facts": b["facts"], "values": b["values"]}
    assert facts_sha(shuffled) == b["sha"]
