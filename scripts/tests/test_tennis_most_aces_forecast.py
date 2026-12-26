from __future__ import annotations

from datetime import UTC, datetime
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def load_forecast():
    path = SCRIPTS / "tennis-most-aces-forecast.py"
    spec = importlib.util.spec_from_file_location("tennis_most_aces_forecast_test", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


FORECAST = load_forecast()


class MostAcesForecastTests(unittest.TestCase):
    def board(self) -> dict[str, str]:
        return {
            "date": "2026-07-29",
            "tour": "ATP",
            "tournament": "Washington",
            "round": "R16",
            "surface": "Hard",
            "player1": "Player One",
            "player2": "Player Two",
            "player1_mean": "8.0",
            "player2_mean": "5.0",
            "rho": "0.22",
            "p_player1": "0.65",
            "p_draw": "0.10",
            "p_player2": "0.25",
            "fair_player1": "1.538",
            "fair_draw": "10.0",
            "fair_player2": "4.0",
            "model": "test",
        }

    def test_registration_is_append_only_and_deduplicated(self) -> None:
        ledger: list[dict[str, str]] = []
        self.assertEqual(FORECAST.register([self.board()], ledger), 1)
        self.assertEqual(FORECAST.register([self.board()], ledger), 0)
        self.assertEqual(len(ledger), 1)
        self.assertEqual(ledger[0]["predicted_outcome"], "P1")
        self.assertIn("NO_ROI", ledger[0]["notes"])

    def test_schedule_rollover_keeps_first_forecast_without_merging_rounds_or_years(self) -> None:
        ledger = []
        first = self.board()
        FORECAST.register([first], ledger)
        later = {**first, "date": "2026-07-30", "p_player1": ".99"}
        self.assertEqual(FORECAST.register([later], ledger), 0)
        self.assertEqual(ledger[0]["p_player1"], first["p_player1"])
        self.assertEqual(FORECAST.register([{**later, "round": "QF"}], ledger), 1)
        self.assertEqual(FORECAST.register([{**later, "date": "2027-07-30"}], ledger), 1)

    def test_historical_duplicate_is_retained_but_excluded_from_forward_scores(self) -> None:
        first = {**self.board(), "forecast_id": "first", "registered_at_utc": "2026-07-28T10:00:00Z", "settlement_status": "settled", "model_brier": ".4", "prediction_correct": "yes"}
        second = {**first, "forecast_id": "second", "date": "2026-07-30", "registered_at_utc": "2026-07-29T10:00:00Z", "model_brier": ".01"}
        ledger = [second, first]
        report = FORECAST.report_payload(ledger)
        self.assertEqual(report["rows_registered"], 2)
        self.assertEqual(report["rows_settled"], 1)
        self.assertEqual(report["rows_quarantined"], 1)
        self.assertEqual(report["status"], "INTEGRITY_REVIEW_REQUIRED")
        self.assertEqual(report["brier"], .4)
        self.assertEqual(FORECAST.audit_duplicate_forecasts(ledger), 1)
        self.assertEqual(second["canonical_forecast_id"], "first")
        self.assertEqual(second["model_brier"], ".01")
        self.assertEqual(second["original_settlement_status"], "settled")
        FORECAST.audit_duplicate_forecasts(ledger)
        self.assertEqual(second["original_settlement_status"], "settled")

    def test_audit_only_cli_does_not_register_or_read_results(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            ledger = Path(temp) / "forecasts.csv"
            FORECAST.write_csv(ledger, [self.board()])
            with (
                patch.object(sys, "argv", ["forecast", "--audit-existing-only", "--ledger", str(ledger), "--report", str(Path(temp) / "report.txt"), "--json", str(Path(temp) / "report.json")]),
                patch.object(FORECAST, "register", side_effect=AssertionError("must not register")),
                patch.object(FORECAST.SETTLE, "load_sackmann_index", side_effect=AssertionError("must not settle")),
                patch.object(FORECAST.SETTLE, "load_oncourt_index", side_effect=AssertionError("must not settle")),
            ):
                self.assertEqual(FORECAST.main(), 0)
            self.assertTrue((Path(temp) / "report.json").exists())

    def test_result_already_available_blocks_new_forward_registration(self) -> None:
        result = {"winner_name": "Player One", "loser_name": "Player Two", "tourney_name": "Washington", "tourney_date": "20260729", "score": "6-4 6-4", "w_ace": "10", "l_ace": "4", "_settlement_source": "oncourt", "round_id": "5"}
        key = ("ATP", 2026, FORECAST.pair_key("Player One", "Player Two"))
        ledger = []
        FORECAST.register([self.board()], ledger, ({}, {key: [result]}))
        self.assertEqual(ledger[0]["settlement_status"], "quarantined")
        self.assertEqual(ledger[0]["integrity_status"], "RESULT_ALREADY_AVAILABLE_AT_REGISTRATION")
        self.assertEqual(FORECAST.report_payload(ledger)["rows_settled"], 0)

    def test_result_matching_rejects_old_and_ambiguous_matches(self) -> None:
        result = {"winner_name": "Player One", "loser_name": "Player Two", "tourney_name": "Washington", "tourney_date": "20260728", "score": "6-4 6-4", "w_ace": "10", "l_ace": "4", "_settlement_source": "oncourt", "round_id": "5"}
        self.assertIsNotNone(FORECAST.choose_forecast_result(self.board(), [result]))
        self.assertIsNone(FORECAST.choose_forecast_result(self.board(), [{**result, "round_id": ""}]))
        self.assertIsNone(FORECAST.choose_forecast_result(self.board(), [{**result, "round_id": "9"}]))
        self.assertIsNone(FORECAST.choose_forecast_result(self.board(), [{**result, "tourney_date": "20260701"}]))
        self.assertIsNone(FORECAST.choose_forecast_result(self.board(), [result, {**result, "tourney_date": "20260729"}]))
        self.assertIsNone(FORECAST.choose_forecast_result(self.board(), [{**result, "tourney_name": "Los Cabos"}]))
        # A tournament-start date needs the same round and an explicit window.
        self.assertIsNone(FORECAST.choose_forecast_result(self.board(), [{**result, "_settlement_source": "sackmann", "round": "QF"}]))

    def test_oncourt_slam_round_identity_uses_board_mapping(self) -> None:
        board = {**self.board(), "tournament": "US Open", "round": "R32"}
        result = {"tourney_name": "U.S. Open - New York", "tourney_date": "20260729", "_settlement_source": "oncourt", "round_id": "6"}
        self.assertIsNotNone(FORECAST.choose_forecast_result(board, [result]))
        self.assertIsNone(FORECAST.choose_forecast_result(board, [{**result, "round_id": "3"}]))


    def test_settlement_scores_actual_ace_outcome_without_prices(self) -> None:
        ledger: list[dict[str, str]] = []
        FORECAST.register([self.board()], ledger)
        result = {
            "winner_name": "Player One",
            "loser_name": "Player Two",
            "tourney_name": "Washington",
            "tourney_date": "20260729",
            "score": "6-4 6-4",
            "w_ace": "10",
            "l_ace": "4",
            "_settlement_source": "oncourt", "round_id": "5",
        }
        key = ("ATP", 2026, FORECAST.pair_key("Player One", "Player Two"))
        with (
            patch.object(FORECAST.SETTLE, "load_sackmann_index", return_value={}),
            patch.object(FORECAST.SETTLE, "load_oncourt_index", return_value={key: [result]}),
            patch.object(FORECAST, "datetime") as mocked_datetime,
        ):
            mocked_datetime.now.return_value = datetime(2026, 7, 30, tzinfo=UTC)
            mocked_datetime.side_effect = lambda *args, **kwargs: datetime(*args, **kwargs)
            self.assertEqual(FORECAST.settle(ledger, Path("."), Path(".")), 1)
        self.assertEqual(ledger[0]["settlement_status"], "settled")
        self.assertEqual(ledger[0]["actual_outcome"], "P1")
        self.assertEqual(ledger[0]["prediction_correct"], "yes")
        self.assertGreater(float(ledger[0]["model_brier"]), 0.0)

    def test_direct_settlement_does_not_invent_count_error(self) -> None:
        board = self.board()
        board.update({
            "model": "most_aces_direct_1x2_v1",
            "player1_mean": "",
            "player2_mean": "",
        })
        ledger: list[dict[str, str]] = []
        FORECAST.register([board], ledger)
        result = {
            "winner_name": "Player One",
            "loser_name": "Player Two",
            "tourney_name": "Washington",
            "tourney_date": "20260729",
            "score": "6-4 6-4",
            "w_ace": "10",
            "l_ace": "4",
            "_settlement_source": "oncourt", "round_id": "5",
        }
        key = ("ATP", 2026, FORECAST.pair_key("Player One", "Player Two"))
        with (
            patch.object(FORECAST.SETTLE, "load_sackmann_index", return_value={}),
            patch.object(FORECAST.SETTLE, "load_oncourt_index", return_value={key: [result]}),
            patch.object(FORECAST, "datetime") as mocked_datetime,
        ):
            mocked_datetime.now.return_value = datetime(2026, 7, 30, tzinfo=UTC)
            mocked_datetime.side_effect = lambda *args, **kwargs: datetime(*args, **kwargs)
            self.assertEqual(FORECAST.settle(ledger, Path("."), Path(".")), 1)
        self.assertEqual(ledger[0]["player1_abs_error"], "")
        self.assertEqual(ledger[0]["player2_abs_error"], "")

    def test_report_compares_direct_and_control_on_paired_events(self) -> None:
        control = self.board()
        control["model"] = "v3_aces_gaussian_copula_rho0.22"
        direct = self.board()
        direct["model"] = "most_aces_direct_1x2_v1"
        ledger: list[dict[str, str]] = []
        FORECAST.register([control, direct], ledger)
        ledger[0].update({
            "settlement_status": "settled",
            "prediction_correct": "yes",
            "actual_outcome": "P1",
            "model_brier": "0.40",
            "model_logloss": "0.70",
        })
        ledger[1].update({
            "settlement_status": "settled",
            "prediction_correct": "yes",
            "actual_outcome": "P1",
            "model_brier": "0.35",
            "model_logloss": "0.65",
        })
        report = FORECAST.report_payload(ledger)
        self.assertEqual(report["paired_comparison"]["paired_events"], 1)
        self.assertAlmostEqual(
            report["paired_comparison"]["brier_delta_direct_minus_control"],
            -0.05,
        )
        self.assertEqual(
            report["models"]["most_aces_direct_1x2_v1"]["rows_settled"],
            1,
        )
        self.assertEqual(report["paired_comparison"]["review_stage"], "BUILDING")
        self.assertEqual(report["paired_comparison"]["next_review_at"], 50)

    def test_paired_review_stages_are_pre_registered(self) -> None:
        self.assertEqual(FORECAST.paired_review_stage(0), ("BUILDING", 50))
        self.assertEqual(FORECAST.paired_review_stage(50), ("EARLY_QA", 100))
        self.assertEqual(FORECAST.paired_review_stage(100), ("DIRECTIONAL_ONLY", 200))
        self.assertEqual(FORECAST.paired_review_stage(200), ("REGISTERED_REVIEW", None))

    def test_report_never_claims_profitability(self) -> None:
        ledger: list[dict[str, str]] = []
        FORECAST.register([self.board()], ledger)
        report = FORECAST.report_payload(ledger)
        self.assertFalse(report["can_claim_profitability"])
        self.assertEqual(report["status"], "EVIDENCE_BUILDING")


if __name__ == "__main__":
    unittest.main()
