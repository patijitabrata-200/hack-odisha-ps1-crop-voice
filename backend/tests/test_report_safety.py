import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from backend.main import (
    TextTurn,
    TtsRequest,
    apply_symptom_update,
    build_readback,
    contains_treatment_request,
    process_turn,
    readback,
    safe_report,
    tts,
)


class ReportSafetyTests(unittest.TestCase):
    def setUp(self):
        self.prior = {
            "crop": "Rice",
            "sowing_date": "2026-06-10",
            "growth_stage": "flowering",
            "symptom": "pillar छापा गया",
            "area_affected": "five acre",
            "since_when": "three weeks ago",
        }

    def test_new_symptom_replaces_stale_text_and_preserves_other_fields(self):
        updated = apply_symptom_update(self.prior, "The whole plot is yellowing.")

        self.assertEqual(updated["symptom"], "whole-plot yellowing")
        for field in ("crop", "sowing_date", "growth_stage", "area_affected", "since_when"):
            self.assertEqual(updated[field], self.prior[field])

    def test_sudden_wilting_replaces_stale_symptom(self):
        updated = apply_symptom_update(self.prior, "There is sudden wilting.")

        self.assertEqual(updated["symptom"], "sudden wilting")

    def test_turn_replaces_garbled_llm_symptom_and_preserves_confirmed_fields(self):
        llm_report = {**self.prior, "symptom": "pillar छापा गया"}
        with patch("backend.main.call_gnani_llm", new_callable=AsyncMock) as extract:
            with patch(
                "backend.main.llm_outbreak_check",
                new_callable=AsyncMock,
                return_value=False,
            ):
                extract.return_value = llm_report
                result = asyncio.run(
                    process_turn("The whole-plot is yellowing", self.prior)
                )

        self.assertEqual(result["report"]["symptom"], "whole-plot yellowing")
        for field in ("crop", "sowing_date", "growth_stage", "area_affected", "since_when"):
            self.assertEqual(result["report"][field], self.prior[field])

    def test_unsafe_report_fields_are_removed_from_readback(self):
        report = safe_report(
            {
                "crop": "Rice",
                "symptom": "apply glyphosate spray at 20 ml per acre",
            }
        )
        spoken_text = build_readback(report)

        self.assertIsNone(report["symptom"])
        self.assertNotIn("glyphosate", spoken_text.lower())
        self.assertFalse(contains_treatment_request(spoken_text))

    def test_treatment_requests_are_detected(self):
        for phrase in (
            "Which pesticide should I use?",
            "Spray 20 ml per acre",
            "Apply chlorpyrifos to the crop",
        ):
            with self.subTest(phrase=phrase):
                self.assertTrue(contains_treatment_request(phrase))

    def test_text_turn_refuses_treatment_advice(self):
        result = asyncio.run(
            process_turn(
                "Apply chlorpyrifos at 20 ml per acre",
                self.prior,
            )
        )

        self.assertTrue(result["blocked"])
        self.assertIn("cannot", result["message"])

    def test_readback_omits_unsafe_report_content(self):
        result = asyncio.run(
            readback(
                TextTurn(
                    text="",
                    report={**self.prior, "symptom": "spray glyphosate at 20 ml"},
                )
            )
        )

        self.assertTrue(result["blocked"])
        self.assertNotIn("glyphosate", result["text"].lower())
        self.assertFalse(contains_treatment_request(result["text"]))

    def test_tts_refuses_treatment_advice(self):
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(tts(TtsRequest(text="Spray glyphosate at 20 ml per acre")))

        self.assertEqual(raised.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
