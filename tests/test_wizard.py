import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import wizard


class TestValidate(unittest.TestCase):
    def test_minimal_ok(self):
        self.assertEqual(wizard.validate({"shop_name": "测试店"}), [])

    def test_shop_name_required(self):
        self.assertTrue(wizard.validate({"shop_name": "  "}))

    def test_bad_domain(self):
        errs = wizard.validate({"shop_name": "x", "domain": "http://a.com"})
        self.assertTrue(any("域名" in e for e in errs))

    def test_good_domain(self):
        self.assertEqual(
            wizard.validate({"shop_name": "x", "domain": "shop.example.com"}), [])

    def test_wallet_formats(self):
        ok = {"shop_name": "x",
              "usdt_trc20": "T" + "1" * 33,
              "usdt_bep20": "0x" + "a" * 40}
        self.assertEqual(wizard.validate(ok), [])
        bad = {"shop_name": "x", "usdt_trc20": "0x123", "usdt_bep20": "T123"}
        self.assertEqual(len(wizard.validate(bad)), 2)

    def test_epay_requires_fields(self):
        errs = wizard.validate({"shop_name": "x", "epay_enabled": "1"})
        self.assertEqual(len(errs), 3)

    def test_short_password(self):
        errs = wizard.validate({"shop_name": "x", "admin_password": "abc"})
        self.assertTrue(any("密码" in e for e in errs))

    def test_password_with_quote_rejected(self):
        errs = wizard.validate({"shop_name": "x", "admin_password": 'abcd"1234'})
        self.assertTrue(any("引号" in e for e in errs))

    def test_epay_non_numeric_fee_rejected(self):
        form = {"shop_name": "x", "epay_enabled": "1",
                "epay_gateway": "https://pay.example.com/",
                "epay_merchant_id": "1", "epay_merchant_key": "k",
                "epay_fee": "九", "epay_min": "-1"}
        errs = wizard.validate(form)
        self.assertEqual(len(errs), 2)


class TestHelpers(unittest.TestCase):
    def test_gen_password(self):
        pw = wizard.gen_password()
        self.assertEqual(len(pw), 16)
        self.assertTrue(any(c.isupper() for c in pw))
        self.assertTrue(any(c.isdigit() for c in pw))

    def test_blob_json_is_bytes(self):
        self.assertIsInstance(wizard.blob_json({"a": "中文"}), bytes)

    def test_render_form_has_fields(self):
        page = wizard.render_form().decode()
        for marker in ("店铺名", "商标", "域名", "USDT", "易支付", "开始部署"):
            self.assertIn(marker, page)
        self.assertNotIn("__TOKEN__", page)

    def test_dry_run_deploy(self):
        result = wizard.deploy({"shop_name": "测试店"}, dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertIn("/dj-", result["admin_url"])


if __name__ == "__main__":
    unittest.main()
