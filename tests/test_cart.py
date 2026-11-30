from server.agent.cart import Cart
from server.core.models import Item


def test_flow2_edits():
    c = Cart([Item(name="milk"), Item(name="bread")])
    assert c.read_back("hi") == "Aapki tokri mein: 1 doodh aur 1 bread. Kya order karun?"
    assert c.apply_edit("bread hata do").op == "remove" and "bread" not in c.lines
    assert c.apply_edit("do doodh kar do").op == "set" and c.lines["milk"].qty == 2
    assert c.apply_edit("aur ande bhi").op == "add" and c.lines["eggs"].qty == 1
    assert not c.apply_edit("haan theek hai").changed


def test_total_spoken():
    c = Cart()
    c.add("milk", 2, 30)
    c.add("bread", 1, 45)
    assert c.total == 105
    assert "ek sau paanch rupaye" in c.read_back("hi")
    assert c.read_back("en").startswith("Your cart has: 2 milk and 1 bread. Total one hundred five rupees")
