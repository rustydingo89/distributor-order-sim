import time

import pytest

from distributor_order_sim import PROFILES, Wholesaler
from distributor_order_sim import files as f
from distributor_order_sim.files import FileDropServer


def wait_for(path, secs=2.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if path.exists():
            return True
        time.sleep(0.01)
    return False


def drop(tmp_path, scenario="success", profile="demo-distributing"):
    w = Wholesaler(PROFILES[profile], scenario)
    return w, FileDropServer(w, tmp_path)


def test_price_list_is_published_with_the_scenario(tmp_path):
    _, srv = drop(tmp_path, "price_changed")
    text = srv.price_list.read_text()
    assert text.splitlines()[0] == "sku,description,qty_available,unit_cost"
    assert "SIM-MAG-15,Sample 15-round magazine (demo),12,12.60" in text
    _, srv = drop(tmp_path / "b", "out_of_stock")
    assert "SIM-MAG-15,Sample 15-round magazine (demo),0,11.25" in srv.price_list.read_text()


def test_csv_round_trip(tmp_path):
    w, srv = drop(tmp_path)
    (srv.inbox / "PO-1.csv").write_text(f.render_csv_request("DEMO-0003", "PO-1", "SIM-MAG-15", 3, "store"))
    assert srv.process_once() == 1
    row = f.parse_csv_reply((srv.replies / "PO-1.csv").read_text())
    assert row["status"] == "ok" and row["qty_confirmed"] == "3" and row["order_no"] == "DD-1001"
    assert srv.process_once() == 0  # not processed twice
    assert w.qty_on_book("PO-1") == 3


def test_csv_error_codes(tmp_path):
    _, srv = drop(tmp_path, "out_of_stock")
    (srv.inbox / "PO-1.csv").write_text(f.render_csv_request("DEMO-0003", "PO-1", "SIM-MAG-15", 3, "store"))
    srv.process_once()
    row = f.parse_csv_reply((srv.replies / "PO-1.csv").read_text())
    assert (row["status"], row["code"]) == ("error", "E04")


def test_wrong_account_is_e01(tmp_path):
    _, srv = drop(tmp_path)
    (srv.inbox / "PO-1.csv").write_text(f.render_csv_request("NOT-MINE", "PO-1", "SIM-MAG-15", 3, "store"))
    srv.process_once()
    assert f.parse_csv_reply((srv.replies / "PO-1.csv").read_text())["code"] == "E01"


def test_lost_reply_writes_nothing(tmp_path):
    w, srv = drop(tmp_path, "timeout")
    (srv.inbox / "PO-1.csv").write_text(f.render_csv_request("DEMO-0003", "PO-1", "SIM-MAG-15", 3, "store"))
    srv.process_once()
    assert not (srv.replies / "PO-1.csv").exists()
    assert w.qty_on_book("PO-1") == 3


def test_half_written_files_wait_for_their_newline(tmp_path):
    _, srv = drop(tmp_path)
    (srv.inbox / "PO-1.csv").write_text("account,po,sku,qty,ship_to_type\nDEMO-0003,PO-1,SIM-MAG-15,3,sto")
    assert srv.process_once() == 0


def test_garbage_is_ignored_not_fatal(tmp_path):
    _, srv = drop(tmp_path)
    (srv.inbox / "x.csv").write_text("not,a,real\nfile,at,all\n")
    srv.process_once()
    assert not list(srv.replies.iterdir())


def test_po_sheet_round_trip(tmp_path):
    w, srv = drop(tmp_path, profile="mock-trade-partners")
    (srv.inbox / "PO-9.txt").write_text(f.render_po_sheet("DEMO-0004", "PO-9", "SIM-MAG-15", 3, "store"))
    srv.process_once()
    kv = f.parse_po_sheet_reply((srv.replies / "PO-9.txt").read_text())
    assert kv["status"] == "CONFIRMED" and kv["quantity confirmed"] == "3" and kv["order number"] == "MTP-1001"
    srv.ship("PO-9")
    ship = f.parse_po_sheet_reply((srv.replies / "PO-9.shipment.txt").read_text())
    assert ship["status"] == "SHIPPED" and ship["tracking"].startswith("SIMTRK")
    assert w.qty_on_book("PO-9") == 3


def test_po_sheet_statuses(tmp_path):
    for scenario, word in (("out_of_stock", "BACKORDERED"), ("partial", "PARTIAL"), ("auth_failure", "REJECTED")):
        _, srv = drop(tmp_path / scenario, scenario, "mock-trade-partners")
        (srv.inbox / "P.txt").write_text(f.render_po_sheet("DEMO-0004", "P", "SIM-MAG-15", 3, "store"))
        srv.process_once()
        assert f.parse_po_sheet_reply((srv.replies / "P.txt").read_text())["status"] == word


def test_background_thread_answers_and_ship_control_file_works(tmp_path):
    w, srv = drop(tmp_path)
    with srv:
        (srv.inbox / "PO-1.csv").write_text(f.render_csv_request("DEMO-0003", "PO-1", "SIM-MAG-15", 3, "store"))
        assert wait_for(srv.replies / "PO-1.csv")
        (srv.inbox / "PO-1.ship").write_text("")
        assert wait_for(srv.replies / "PO-1.shipment.csv")
    assert w.book["PO-1"].shipped


def test_a_rest_wholesaler_cannot_be_a_file_server(tmp_path):
    with pytest.raises(ValueError, match="csv_drop or po_sheet"):
        FileDropServer(Wholesaler(PROFILES["example-wholesale"]), tmp_path)
