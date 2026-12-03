"""Verify OFX parsing of the credit card and non-ASCII cases without a database."""

import unittest

from otm.importing.ofx import parse_ofx

_CARD_OFX = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>
<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS><DTSERVER>20260401000000</DTSERVER><LANGUAGE>ENG</LANGUAGE></SONRS></SIGNONMSGSRSV1>
<CREDITCARDMSGSRSV1><CCSTMTTRNRS><TRNUID>1</TRNUID><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS><CCSTMTRS><CURDEF>NZD</CURDEF><CCACCTFROM><ACCTID>{acctid}</ACCTID></CCACCTFROM>
<BANKTRANLIST><DTSTART>20260301</DTSTART><DTEND>20260331</DTEND>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260320</DTPOSTED><TRNAMT>-21.36</TRNAMT><FITID>2026032020260320</FITID><NAME>{name}</NAME><MEMO>FXAmnt=17.30</MEMO></STMTTRN>
</BANKTRANLIST><LEDGERBAL><BALAMT>-21.36</BALAMT><DTASOF>20260331</DTASOF></LEDGERBAL></CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>
"""


class ParseOfxTests(unittest.TestCase):
    """Check that a card file parses, including text that is not ASCII.

    Example:
        >>> # python -m unittest discover -s tests -p test_ofx_import.py
    """

    def test_card_file_has_only_an_account_id_and_negative_purchases(self) -> None:
        """A card OFX carries no bank or branch id, and a purchase is negative."""
        account = parse_ofx(_CARD_OFX.format(acctid="4321", name="Cafe").encode("utf-8"))

        self.assertEqual(account.account_id, "4321")
        transaction = account.statement.transactions[0]
        self.assertEqual(str(transaction.amount), "-21.36")
        self.assertEqual(transaction.id, "2026032020260320")

    def test_non_ascii_text_in_a_utf8_xml_file_is_kept(self) -> None:
        """A masked account number and an accented name must not fail the import."""
        account = parse_ofx(_CARD_OFX.format(acctid="\u2022\u2022\u2022\u2022 4321", name="Caf\u00e9 Zo\u00eb").encode("utf-8"))

        self.assertEqual(account.account_id, "\u2022\u2022\u2022\u2022 4321")
        self.assertEqual(account.statement.transactions[0].payee, "Caf\u00e9 Zo\u00eb")


if __name__ == "__main__":
    unittest.main()
