import importlib
import os
import math
import sqlite3
import tempfile
import tomllib
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from advanced_analyzer import (
    BivariatePoissonModel,
    DixonColesModel,
    beta_smoothed_percentage,
    build_prematch_training_rows,
)
from alternative_markets import (
    CardPredictor,
    MatchResultPredictor,
    negative_binomial_probability,
    poisson_probability,
)
from api_football import APIFootball
from best_bet_finder import BestBetFinder
from betboy_v3_ml_engine import BacktestingEngine, MLEnsemble, MatchFeatures
from betting_math import BettingMathError, evaluate_market_price
from clv_tracker import CLVTracker
from config_loader import load_app_config
import data_engine
import league_catalog
from league_catalog import (
    ALTERNATIVE_MARKET_LEAGUES,
    ANALYZER_LEAGUE_IDS,
    LEAGUES,
    LEAGUE_BY_CODE,
    LEAGUE_BY_ID,
    league_label_for_code,
)
from red_card_impact_predictor import RedCardImpactPredictor
from scanners.basketball_scanner import BasketballScanner
from scanners.cricket_scanner import CricketScanner
from scanners.esports_scanner import EsportsScanner
from scanners.tennis_scanner import TennisScanner
from season_utils import (
    current_season_start_year,
    current_season_start_year_for_id,
)
from smart_bet_finder import SmartBetFinder
from train_ml_models import FeatureEngineer, HistoricalDataCollector
from ultra_live_scanner_v3 import UltraLiveScanner


class ConfigLoaderTests(unittest.TestCase):
    def test_env_overrides_ini(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.ini"
            config_path.write_text("[api]\napi_football_key = ini_key\n", encoding="utf-8")

            old_value = os.environ.get("API_FOOTBALL_KEY")
            os.environ["API_FOOTBALL_KEY"] = "env_key"
            try:
                config = load_app_config(config_path=config_path)
            finally:
                if old_value is None:
                    os.environ.pop("API_FOOTBALL_KEY", None)
                else:
                    os.environ["API_FOOTBALL_KEY"] = old_value

            self.assertEqual(config.api_football_key, "env_key")


class DeploymentConfigTests(unittest.TestCase):
    def test_streamlit_request_protections_are_enabled(self):
        config_path = Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml"
        config = tomllib.loads(config_path.read_text(encoding="utf-8"))

        self.assertIs(config["server"]["enableXsrfProtection"], True)
        self.assertIs(config["server"]["enableCORS"], True)


class SmartBetFinderTests(unittest.TestCase):
    @staticmethod
    def _validation():
        now = datetime.now(timezone.utc)
        return {
            "btts_yes": {
                "calibrated": True,
                "out_of_sample": True,
                "sample_size": 500,
                "calibration_bins": 5,
                "min_bin_size": 40,
                "expected_calibration_error": 0.02,
                "max_calibration_error": 0.07,
                "calibration_coverage": 0.90,
                "method": "expanding_window_isotonic",
                "model_version": "test-v1",
                "validation_start": (now - timedelta(days=180)).isoformat(),
                "validation_end": (now - timedelta(days=1)).isoformat(),
                "league_ids": [39],
            }
        }

    @classmethod
    def _analysis(cls, **updates):
        payload = {
            "fixture_id": 123,
            "league_id": 39,
            "fixture_date": (
                datetime.now(timezone.utc) + timedelta(days=1)
            ).isoformat(),
            "market_validation": cls._validation(),
        }
        payload.update(updates)
        return payload

    @staticmethod
    def _quote(odds=2.1):
        return {
            "best_odds": odds,
            "bookmaker": "TestBook",
            "all_odds": {"TestBook": odds},
            "source": "test_api",
            "quoted_at": datetime.now(timezone.utc).isoformat(),
        }

    @classmethod
    def _btts_quotes(cls):
        return {
            "btts_yes": cls._quote(2.1),
            "btts_no": cls._quote(1.8),
        }

    def test_value_bets_require_real_market_price(self):
        finder = SmartBetFinder()
        finder.odds_client.get_match_odds = lambda *args, **kwargs: {}

        bets = finder.find_value_bets(
            self._analysis(btts_probability=80),
            home_team="Home",
            away_team="Away",
        )

        self.assertEqual(bets, [])

    def test_model_only_output_is_explicitly_non_actionable(self):
        estimates = SmartBetFinder().find_model_signals(
            {"btts_probability": 80.0}
        )

        self.assertEqual(len(estimates), 1)
        self.assertEqual(estimates[0].recommendation_type, "EXPLORATORY_ESTIMATE")
        self.assertFalse(estimates[0].calibrated)
        self.assertFalse(estimates[0].actionable)
        self.assertIsNone(estimates[0].real_odds)
        self.assertIsNone(estimates[0].kelly_stake)

    def test_value_bet_uses_market_price_only_after_model_probability(self):
        finder = SmartBetFinder()
        finder.odds_client.get_match_odds = lambda *args, **kwargs: self._btts_quotes()

        bets = finder.find_value_bets(
            self._analysis(btts_probability=80),
            home_team="Home",
            away_team="Away",
        )

        self.assertEqual(len(bets), 1)
        self.assertEqual(bets[0].sub_market, "btts_yes")
        self.assertAlmostEqual(bets[0].risk_adjusted_probability, 73.0)
        self.assertAlmostEqual(bets[0].edge, 25.4, places=1)
        self.assertGreater(bets[0].point_edge, 30)
        self.assertLessEqual(bets[0].kelly_stake, 2.0)
        self.assertTrue(bets[0].calibrated)
        self.assertEqual(bets[0].recommendation_type, "SHADOW_VALUE")
        self.assertFalse(bets[0].actionable)
        self.assertTrue(bets[0].price_passed)
        self.assertEqual(bets[0].evidence_stage, "SHADOW")
        self.assertEqual(bets[0].bookmaker, "TestBook")
        self.assertAlmostEqual(
            bets[0].no_vig_market_probability,
            46.2,
            places=1,
        )
        self.assertAlmostEqual(bets[0].model_market_gap, 33.8, places=1)

    def test_value_bet_requires_exact_fixture_binding(self):
        finder = SmartBetFinder()
        calls = []
        finder.odds_client.get_match_odds = lambda *args, **kwargs: calls.append(
            (args, kwargs)
        ) or self._btts_quotes()

        analysis = self._analysis(btts_probability=80)
        analysis.pop("fixture_id")
        bets = finder.find_value_bets(
            analysis,
            home_team="Home",
            away_team="Away",
        )

        self.assertEqual(bets, [])
        self.assertEqual(calls, [])

    def test_kelly_output_is_bankroll_percent(self):
        finder = SmartBetFinder()
        stake_percent = finder._calculate_kelly_stake(80, 2.0)

        self.assertEqual(stake_percent, 2.0)

    def test_bad_quote_does_not_discard_valid_market_values(self):
        finder = SmartBetFinder()
        parsed = finder.odds_client._parse_api_football_odds([{
            "bookmakers": [{
                "name": "Book",
                "bets": [{
                    "name": "Both Teams Score",
                    "values": [
                        {"value": "Yes", "odd": "bad"},
                        {"value": "No", "odd": "2.05"},
                    ],
                }],
            }],
        }])

        self.assertNotIn("btts_yes", parsed)
        self.assertEqual(parsed["btts_no"]["best_odds"], 2.05)

    def test_fuzzy_odds_fixture_binding_rejects_large_kickoff_gap(self):
        kickoff = datetime.now(timezone.utc)

        self.assertTrue(SmartBetFinder().odds_client._kickoff_matches(
            kickoff.isoformat(),
            (kickoff + timedelta(minutes=90)).isoformat(),
        ))
        self.assertFalse(SmartBetFinder().odds_client._kickoff_matches(
            kickoff.isoformat(),
            (kickoff + timedelta(hours=3)).isoformat(),
        ))

    def test_value_bets_require_calibrated_market(self):
        finder = SmartBetFinder()
        finder.odds_client.get_match_odds = lambda *args, **kwargs: self._btts_quotes()

        analysis = self._analysis(btts_probability=80)
        analysis.pop("market_validation")
        analysis["validated_markets"] = ["btts_yes"]
        bets = finder.find_value_bets(
            analysis,
            home_team="Home",
            away_team="Away",
        )

        self.assertEqual(bets, [])

    def test_stale_quote_is_rejected(self):
        finder = SmartBetFinder()
        stale_quote = self._quote()
        stale_quote["quoted_at"] = (
            datetime.now(timezone.utc) - timedelta(hours=1)
        ).isoformat()
        quotes = self._btts_quotes()
        quotes["btts_yes"] = stale_quote
        finder.odds_client.get_match_odds = lambda *args, **kwargs: quotes

        bets = finder.find_value_bets(
            self._analysis(btts_probability=80),
            home_team="Home",
            away_team="Away",
        )

        self.assertEqual(bets, [])

    def test_provider_quote_requires_its_own_update_timestamp(self):
        finder = SmartBetFinder()
        payload = [{
            "bookmakers": [{
                "name": "Book",
                "bets": [{
                    "name": "Both Teams Score",
                    "values": [{"value": "Yes", "odd": "2.10"}],
                }],
            }],
        }]
        quotes = finder.odds_client._parse_api_football_odds(payload)

        odds, _, is_real = finder.get_odds("btts_yes", market_odds=quotes)

        self.assertIsNone(odds)
        self.assertFalse(is_real)

    def test_provider_quote_preserves_provider_update_timestamp(self):
        finder = SmartBetFinder()
        quoted_at = datetime.now(timezone.utc).isoformat()
        quotes = finder.odds_client._parse_api_football_odds([{
            "update": quoted_at,
            "bookmakers": [{
                "name": "Book",
                "bets": [{
                    "name": "Both Teams Score",
                    "values": [{"value": "Yes", "odd": "2.10"}],
                }],
            }],
        }])

        odds, bookmaker, is_real = finder.get_odds(
            "btts_yes",
            market_odds=quotes,
        )

        self.assertEqual(odds, 2.10)
        self.assertEqual(bookmaker, "Book")
        self.assertTrue(is_real)
        self.assertEqual(quotes["btts_yes"]["quoted_at"], quoted_at)

    def test_incomplete_market_cannot_pass_quote_integrity_gate(self):
        finder = SmartBetFinder()
        finder.odds_client.get_match_odds = lambda *args, **kwargs: {
            "btts_yes": self._quote(2.1),
        }

        bets = finder.find_value_bets(
            self._analysis(btts_probability=80),
            home_team="Home",
            away_team="Away",
        )

        self.assertEqual(bets, [])

    def test_calibration_haircut_removes_fragile_point_edge(self):
        finder = SmartBetFinder()
        finder.odds_client.get_match_odds = lambda *args, **kwargs: {
            "btts_yes": self._quote(2.0),
            "btts_no": self._quote(2.0),
        }

        bets = finder.find_value_bets(
            self._analysis(btts_probability=55),
            home_team="Home",
            away_team="Away",
        )

        self.assertEqual(bets, [])

    def test_only_one_correlated_selection_is_staked_per_fixture(self):
        finder = SmartBetFinder()
        validations = self._validation()
        validations["over_2.5"] = dict(validations["btts_yes"])
        finder.odds_client.get_match_odds = lambda *args, **kwargs: {
            **self._btts_quotes(),
            "over_2.5": self._quote(2.0),
            "under_2.5": self._quote(1.9),
        }

        bets = finder.find_value_bets(
            self._analysis(
                btts_probability=80,
                **{
                    "over_2.5_probability": 75,
                    "market_validation": validations,
                },
            ),
            home_team="Home",
            away_team="Away",
        )

        self.assertEqual(len(bets), 1)
        self.assertEqual(bets[0].sub_market, "btts_yes")

    def test_probability_units_are_explicit_and_coherent(self):
        finder = SmartBetFinder()
        percent = finder._extract_all_probabilities({
            "match_result": {
                "home_win": 0.8,
                "draw": 49.2,
                "away_win": 50.0,
                "probability_unit": "percent",
            },
            "btts": {
                "yes": 61.0,
                "no": 39.0,
                "probability_unit": "percent",
            },
        })
        decimal = finder._extract_all_probabilities({
            "match_result": {
                "home_win": 0.4,
                "draw": 0.3,
                "away_win": 0.3,
                "probability_unit": "decimal",
            },
        })
        incoherent = finder._extract_all_probabilities({
            "match_result": {
                "home_win": 60,
                "draw": 30,
                "away_win": 30,
                "probability_unit": "percent",
            },
        })

        self.assertEqual(percent["home_win"], 0.8)
        self.assertEqual(percent["btts_yes"], 61.0)
        self.assertEqual(decimal["home_win"], 40.0)
        self.assertTrue({'home_win', 'draw', 'away_win'}.isdisjoint(incoherent))

    def test_calibration_must_precede_fixture_and_cover_league(self):
        wrong_league = self._analysis(btts_probability=80)
        wrong_league["market_validation"]["btts_yes"]["league_ids"] = [78]
        future_validation = self._analysis(btts_probability=80)
        future_validation["market_validation"]["btts_yes"]["validation_end"] = (
            datetime.now(timezone.utc) + timedelta(days=2)
        ).isoformat()
        fractional_sample = self._analysis(btts_probability=80)
        fractional_sample["market_validation"]["btts_yes"]["sample_size"] = 200.9

        self.assertEqual(SmartBetFinder._validated_markets(wrong_league), {})
        self.assertEqual(SmartBetFinder._validated_markets(future_validation), {})
        self.assertEqual(SmartBetFinder._validated_markets(fractional_sample), {})


class BettingMathTests(unittest.TestCase):
    def test_negative_kelly_is_zero(self):
        metrics = evaluate_market_price(40, 2.0)

        self.assertLess(metrics.expected_roi, 0)
        self.assertEqual(metrics.kelly_fraction, 0)

    def test_invalid_decimal_odds_are_rejected(self):
        with self.assertRaises(BettingMathError):
            evaluate_market_price(60, 1.0)
        with self.assertRaises(BettingMathError):
            evaluate_market_price(True, 2.0)
        with self.assertRaises(BettingMathError):
            evaluate_market_price(60, 2.0, kelly_fraction=float("nan"))
        with self.assertRaises(BettingMathError):
            evaluate_market_price(60, 2.0, kelly_cap=True)

    def test_kelly_uses_risk_adjusted_probability(self):
        metrics = evaluate_market_price(
            60,
            2.0,
            probability_haircut=7.0,
        )

        self.assertAlmostEqual(metrics.expected_roi, 20.0)
        self.assertAlmostEqual(metrics.risk_adjusted_expected_roi, 6.0)
        self.assertAlmostEqual(metrics.kelly_fraction, 0.015)


class GoalModelTests(unittest.TestCase):
    def test_small_empirical_rate_is_beta_smoothed(self):
        self.assertAlmostEqual(beta_smoothed_percentage(100.0, 2), 75.0)
        self.assertAlmostEqual(beta_smoothed_percentage(50.0, 20), 50.0)
        with self.assertRaises(ValueError):
            beta_smoothed_percentage(50.0, 20.5)

    def test_zero_dependence_matches_independent_btts_formula(self):
        home_rate = 1.4
        away_rate = 1.1
        expected = (
            (1 - math.exp(-home_rate))
            * (1 - math.exp(-away_rate))
            * 100
        )

        dixon_coles = DixonColesModel(rho=0.0)
        bivariate = BivariatePoissonModel(covariance=0.0)

        self.assertAlmostEqual(
            dixon_coles.calculate_btts_probability(home_rate, away_rate),
            expected,
            places=5,
        )
        self.assertAlmostEqual(
            bivariate.calculate_btts_probability(home_rate, away_rate),
            expected,
            places=5,
        )

    def test_dixon_coles_tau_uses_goal_rates(self):
        model = DixonColesModel(rho=-0.05)
        self.assertAlmostEqual(model.tau(0, 0, 1.4, 1.1), 1.077)
        self.assertAlmostEqual(model.tau(1, 0, 1.4, 1.1), 0.945)

    def test_unknown_running_stoppage_time_is_not_a_final_whistle(self):
        scanner = UltraLiveScanner.__new__(UltraLiveScanner)

        btts = scanner._calculate_btts_probability(1, 0, 1.4, 1.1, 93)
        next_goal = scanner._calculate_next_goal(1, 0, 1.4, 1.1, 93, {})

        self.assertIsNone(btts['probability'])
        self.assertIsNone(next_goal['home_prob'])
        self.assertIsNone(next_goal['away_prob'])
        self.assertIsNone(next_goal['no_goal_prob'])

    def test_count_distributions_are_normalized_and_have_expected_mean(self):
        self.assertEqual(poisson_probability(0, 0), 1.0)
        probabilities = [negative_binomial_probability(k, 4.0, 0.3) for k in range(100)]
        self.assertAlmostEqual(sum(probabilities), 1.0, places=6)
        self.assertAlmostEqual(
            sum(k * probability for k, probability in enumerate(probabilities)),
            4.0,
            places=5,
        )

    def test_high_rate_score_matrix_keeps_its_tail_mass(self):
        matrix = MatchResultPredictor(39).calculate_score_probability(8.0, 8.0)
        home_mean = sum(home * probability for (home, _), probability in matrix.items())
        away_mean = sum(away * probability for (_, away), probability in matrix.items())

        self.assertAlmostEqual(sum(matrix.values()), 1.0, places=10)
        self.assertAlmostEqual(home_mean, 8.0, places=4)
        self.assertAlmostEqual(away_mean, 8.0, places=4)

    def test_low_score_cutoff_rejects_materially_truncated_mass(self):
        with self.assertRaises(ValueError):
            MatchResultPredictor(39).calculate_score_probability(
                4.0,
                4.0,
                max_goals=5,
            )

    def test_two_way_totals_reject_push_lines_and_noninteger_scores(self):
        predictor = MatchResultPredictor(39)

        with self.assertRaises(ValueError):
            predictor.calculate_over_under(1.4, 1.1, thresholds=[2.0])
        with self.assertRaises(ValueError):
            predictor.calculate_team_strength(["1"] * 5, [1] * 5, True)


class SeasonUtilsTests(unittest.TestCase):
    def test_catalog_reload_updates_existing_mapping_references(self):
        mapping_reference = ANALYZER_LEAGUE_IDS
        added_codes = (
            "ENG3", "ENG4", "DEN1", "NOR1", "GRE1", "CZE1", "ROU1", "SRB1",
            "CRO1", "UKR1", "POL1", "SVK1", "ARG1", "COL1", "IDN1", "ECU1",
            "SWE2", "NOR2", "DEN2", "IS1", "FIN1", "FIN2", "HUN1", "UNL",
            "ESP2", "ITA2", "FRA2", "GER3", "TUR2", "POR2", "BEL2", "AUT2",
            "SUI2", "KSA1", "ISR1", "CYP1", "BUL1", "RSA1",
        )
        for code in added_codes:
            mapping_reference.pop(code)

        try:
            self.assertEqual(len(mapping_reference), 28)
        finally:
            reloaded_catalog = importlib.reload(league_catalog)

        self.assertIs(reloaded_catalog.ANALYZER_LEAGUE_IDS, mapping_reference)
        self.assertEqual(len(mapping_reference), 66)

    def test_all_football_workspaces_share_the_same_66_leagues(self):
        canonical_ids = {league.league_id for league in LEAGUES}

        self.assertEqual(len(LEAGUES), 66)
        self.assertEqual(len(LEAGUE_BY_CODE), 66)
        self.assertEqual(len(ANALYZER_LEAGUE_IDS), 66)
        self.assertEqual(len(ALTERNATIVE_MARKET_LEAGUES), 66)
        self.assertSetEqual(set(ANALYZER_LEAGUE_IDS.values()), canonical_ids)
        self.assertSetEqual(set(ALTERNATIVE_MARKET_LEAGUES), canonical_ids)
        self.assertSetEqual(
            set(data_engine.DataEngine.LEAGUES_CONFIG.values()),
            canonical_ids,
        )

    def test_new_league_codes_have_labels_and_correct_season_modes(self):
        self.assertEqual(ANALYZER_LEAGUE_IDS["ENG3"], 41)
        self.assertEqual(ANALYZER_LEAGUE_IDS["ARG1"], 128)
        self.assertEqual(league_label_for_code("NOR1"), "Norway: Eliteserien")
        self.assertEqual(current_season_start_year("NOR1", date(2026, 2, 1)), 2026)
        self.assertEqual(ANALYZER_LEAGUE_IDS["UNL"], 5)
        self.assertEqual(league_label_for_code("UNL"), "World: UEFA Nations League")
        self.assertEqual(current_season_start_year_for_id(5, date(2026, 9, 24)), 2026)
        self.assertEqual(current_season_start_year_for_id(5, date(2027, 3, 1)), 2026)

    def test_nordic_second_tiers_have_verified_ids_and_season_modes(self):
        self.assertEqual(ANALYZER_LEAGUE_IDS["SWE2"], 114)
        self.assertEqual(ANALYZER_LEAGUE_IDS["NOR2"], 104)
        self.assertEqual(ANALYZER_LEAGUE_IDS["DEN2"], 120)
        self.assertEqual(ANALYZER_LEAGUE_IDS["IS1"], 164)
        self.assertEqual(league_label_for_code("SWE2"), "Sweden: Superettan")
        self.assertEqual(league_label_for_code("IS1"), "Iceland: Úrvalsdeild")
        self.assertEqual(current_season_start_year("SWE2", date(2026, 2, 1)), 2026)
        self.assertEqual(current_season_start_year("NOR2", date(2026, 2, 1)), 2026)
        self.assertEqual(current_season_start_year("IS1", date(2026, 2, 1)), 2026)
        # Denmark 2nd tier rolls over in summer like the Superliga
        self.assertEqual(current_season_start_year("DEN2", date(2026, 2, 1)), 2025)
        self.assertEqual(current_season_start_year("DEN2", date(2026, 8, 1)), 2026)

    def test_finland_leagues_have_verified_ids_and_calendar_year_mode(self):
        self.assertEqual(ANALYZER_LEAGUE_IDS["FIN1"], 244)
        self.assertEqual(ANALYZER_LEAGUE_IDS["FIN2"], 245)
        self.assertEqual(league_label_for_code("FIN1"), "Finland: Veikkausliiga")
        self.assertEqual(league_label_for_code("FIN2"), "Finland: Ykkönen")
        self.assertEqual(current_season_start_year("FIN1", date(2026, 2, 1)), 2026)
        self.assertEqual(current_season_start_year("FIN2", date(2026, 2, 1)), 2026)

    def test_november_2026_additions_have_verified_ids_and_summer_rollover(self):
        expected = {
            "ESP2": 141, "ITA2": 136, "FRA2": 62, "GER3": 80, "TUR2": 204, "POR2": 95, "BEL2": 145,
            "AUT2": 219, "SUI2": 208, "KSA1": 307, "ISR1": 383, "CYP1": 318, "BUL1": 172, "RSA1": 288,
        }
        for code, league_id in expected.items():
            self.assertEqual(ANALYZER_LEAGUE_IDS[code], league_id)
            self.assertEqual(current_season_start_year(code, date(2026, 11, 2)), 2026)
            self.assertEqual(current_season_start_year(code, date(2027, 3, 1)), 2026)
        self.assertEqual(league_label_for_code("ESP2"), "Spain: Segunda División")
        self.assertEqual(league_label_for_code("SUI2"), "Switzerland: Challenge League")
        self.assertNotIn(98, ALTERNATIVE_MARKET_LEAGUES)
        self.assertNotIn(99, ALTERNATIVE_MARKET_LEAGUES)

    def test_european_season_rolls_in_july(self):
        self.assertEqual(current_season_start_year("PL", date(2026, 6, 30)), 2025)
        self.assertEqual(current_season_start_year("PL", date(2026, 7, 1)), 2026)

    def test_calendar_year_league_uses_current_year(self):
        self.assertEqual(current_season_start_year("BSA", date(2026, 2, 1)), 2026)

    def test_provider_verified_ids_have_one_canonical_meaning(self):
        self.assertEqual(ANALYZER_LEAGUE_IDS["SPL"], 265)
        self.assertEqual(LEAGUE_BY_ID[265].country, "Chile")
        self.assertEqual(LEAGUE_BY_ID[292].name, "K League 1")
        self.assertEqual(LEAGUE_BY_ID[274].country, "Indonesia")

    def test_calendar_year_season_by_id(self):
        self.assertEqual(
            current_season_start_year_for_id(292, date(2026, 2, 1)),
            2026,
        )
        self.assertEqual(
            current_season_start_year_for_id(188, date(2026, 7, 1)),
            2025,
        )


class MLFeatureTests(unittest.TestCase):
    def test_current_match_result_cannot_change_its_own_features(self):
        history = [
            (1, 1),
            (0, 1),
            (2, 0),
            (1, 2),
            (0, 0),
        ]
        rows = []
        for index, (home_goals, away_goals) in enumerate(history, start=1):
            rows.append({
                "id": index,
                "date": f"2026-01-{index:02d}",
                "league_code": "PL",
                "home_team_id": 1,
                "away_team_id": 2,
                "home_goals": home_goals,
                "away_goals": away_goals,
                "btts": int(home_goals > 0 and away_goals > 0),
            })

        with_btts = rows + [{
            "id": 6,
            "date": "2026-01-06",
            "league_code": "PL",
            "home_team_id": 1,
            "away_team_id": 2,
            "home_goals": 2,
            "away_goals": 2,
            "btts": 1,
        }]
        without_btts = rows + [{
            "id": 6,
            "date": "2026-01-06",
            "league_code": "PL",
            "home_team_id": 1,
            "away_team_id": 2,
            "home_goals": 5,
            "away_goals": 0,
            "btts": 0,
        }]

        X_with, y_with = build_prematch_training_rows(pd.DataFrame(with_btts))
        X_without, y_without = build_prematch_training_rows(pd.DataFrame(without_btts))

        np.testing.assert_allclose(X_with[0], X_without[0])
        self.assertEqual(X_with[0][0], 40.0)
        self.assertNotEqual(y_with[0], y_without[0])

    def test_same_day_results_are_invisible_to_all_same_day_rows(self):
        rows = []
        scores = [(1, 0), (0, 1), (1, 1), (2, 0), (0, 0)]
        for index, (home_goals, away_goals) in enumerate(scores, start=1):
            rows.append({
                "id": index,
                "date": f"2026-02-{index:02d}T12:00:00Z",
                "league_code": "PL",
                "home_team_id": 1,
                "away_team_id": 2,
                "home_goals": home_goals,
                "away_goals": away_goals,
                "btts": int(home_goals > 0 and away_goals > 0),
            })
        rows.extend((
            {
                "id": 6,
                "date": "2026-02-06T12:00:00Z",
                "league_code": "PL",
                "home_team_id": 1,
                "away_team_id": 2,
                "home_goals": 5,
                "away_goals": 0,
                "btts": 0,
            },
            {
                "id": 7,
                "date": "2026-02-06T20:00:00Z",
                "league_code": "PL",
                "home_team_id": 1,
                "away_team_id": 2,
                "home_goals": 0,
                "away_goals": 5,
                "btts": 0,
            },
        ))

        X, y, dates = build_prematch_training_rows(
            pd.DataFrame(rows),
            return_dates=True,
        )

        self.assertEqual(len(X), 2)
        np.testing.assert_allclose(X[0], X[1])
        self.assertEqual(list(y), [0, 0])
        self.assertEqual(dates[0], dates[1])

    def test_separate_trainer_uses_the_same_daily_information_boundary(self):
        records = []
        for index, (home_goals, away_goals) in enumerate(
            [(1, 0), (0, 1), (1, 1), (2, 0), (0, 0)],
            start=1,
        ):
            records.append({
                "fixture_id": index,
                "date": f"2026-03-{index:02d}T12:00:00Z",
                "league_id": 39,
                "home_team_id": 1,
                "away_team_id": 2,
                "home_goals": home_goals,
                "away_goals": away_goals,
                "result_code": 0 if home_goals > away_goals else 1 if home_goals == away_goals else 2,
                "btts": int(home_goals > 0 and away_goals > 0),
                "over_25": int(home_goals + away_goals > 2.5),
                "total_goals": home_goals + away_goals,
            })
        for fixture_id, kickoff, score in (
            (6, "2026-03-06T12:00:00Z", (5, 0)),
            (7, "2026-03-06T20:00:00Z", (0, 5)),
        ):
            home_goals, away_goals = score
            records.append({
                "fixture_id": fixture_id,
                "date": kickoff,
                "league_id": 39,
                "home_team_id": 1,
                "away_team_id": 2,
                "home_goals": home_goals,
                "away_goals": away_goals,
                "result_code": 0 if home_goals > away_goals else 2,
                "btts": 0,
                "over_25": 1,
                "total_goals": 5,
            })

        features = FeatureEngineer(pd.DataFrame(records)).calculate_features()

        self.assertEqual(len(features), 2)
        feature_columns = MatchFeatures.feature_names()
        np.testing.assert_allclose(
            features.iloc[0][feature_columns].astype(float),
            features.iloc[1][feature_columns].astype(float),
        )


class DataEngineMigrationTests(unittest.TestCase):
    def test_unreachable_postgres_falls_back_to_sqlite(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "fallback.db"
            original_url = data_engine._SUPABASE_URL_CACHE

            def connection_for_backend(engine):
                if engine.use_postgres:
                    raise RuntimeError("tenant not found")
                return sqlite3.connect(engine.db_path)

            try:
                data_engine._SUPABASE_URL_CACHE = "postgresql://configured.invalid/db"
                with patch("data_engine._check_postgres", return_value=True), patch.object(
                    data_engine.DataEngine,
                    "_get_connection",
                    connection_for_backend,
                ):
                    engine = data_engine.DataEngine(api_key="test", db_path=str(db_path))
            finally:
                data_engine._SUPABASE_URL_CACHE = original_url

            self.assertFalse(engine.use_postgres)
            self.assertIsNone(engine.supabase_url)
            self.assertIn("SQLite", engine.database_warning)
            self.assertEqual(engine.get_match_count(), 0)

    def test_legacy_sqlite_matches_schema_is_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.db"
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE teams (
                    team_id INTEGER,
                    name TEXT,
                    short_name TEXT,
                    league_code TEXT,
                    last_updated TEXT
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE matches (
                    match_id INTEGER,
                    home_team_id INTEGER,
                    away_team_id INTEGER,
                    league_code TEXT,
                    match_date TEXT,
                    home_score INTEGER,
                    away_score INTEGER,
                    status TEXT,
                    btts INTEGER,
                    total_goals INTEGER,
                    last_updated TEXT
                )
                """
            )
            cur.execute("INSERT INTO teams VALUES (1, 'Home FC', 'HOM', 'PL', 'now')")
            cur.execute("INSERT INTO teams VALUES (2, 'Away FC', 'AWY', 'PL', 'now')")
            cur.execute(
                "INSERT INTO matches VALUES (10, 1, 2, 'PL', '2025-05-01', 2, 1, 'FT', 1, 3, 'now')"
            )
            conn.commit()
            conn.close()

            data_engine._SUPABASE_URL_CACHE = None
            engine = data_engine.DataEngine(api_key="test", db_path=str(db_path))

            self.assertEqual(engine.get_match_count("PL"), 1)
            stats = engine.get_team_stats(1, "PL", "home")
            self.assertEqual(stats["matches_played"], 1)
            self.assertEqual(stats["avg_scored"], 2.0)

            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(matches)")
            columns = {row[1] for row in cur.fetchall()}
            cur.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            tables = {row[0] for row in cur.fetchall()}
            conn.close()

            self.assertIn("id", columns)
            self.assertIn("home_goals", columns)
            self.assertIn("matches_legacy", tables)

    def test_no_data_is_none_and_observed_zero_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "stats.db"
            data_engine._SUPABASE_URL_CACHE = None
            engine = data_engine.DataEngine(api_key="test", db_path=str(db_path))

            empty = engine.get_team_stats(1, "PL", "home")
            self.assertEqual(empty["matches_played"], 0)
            self.assertIsNone(empty["avg_scored"])

            conn = sqlite3.connect(db_path)
            try:
                conn.execute(
                    """
                    INSERT INTO matches (
                        id, league_code, league_id, date, home_team, away_team,
                        home_team_id, away_team_id, home_goals, away_goals,
                        btts, total_goals, fetched_at
                    ) VALUES (1, 'PL', 39, '2026-01-01', 'Home', 'Away',
                              1, 2, 0, 0, 0, 0, 'now')
                    """
                )
                conn.commit()
            finally:
                conn.close()

            stats = engine.get_team_stats(1, "PL", "home")
            form = engine.get_recent_form(1, "PL", "home")
            league = engine.get_league_stats("PL")
            self.assertEqual(stats["avg_scored"], 0.0)
            self.assertEqual(stats["avg_conceded"], 0.0)
            self.assertEqual(stats["btts_rate"], 0.0)
            self.assertEqual(form["avg_scored"], 0.0)
            self.assertEqual(league["avg_total_goals"], 0.0)

    def test_finished_fixture_with_missing_score_is_not_stored_as_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "fetch.db"
            data_engine._SUPABASE_URL_CACHE = None
            engine = data_engine.DataEngine(api_key="test", db_path=str(db_path))
            response = Mock(status_code=200)
            response.json.return_value = {
                "response": [{
                    "fixture": {"id": 7, "date": "2026-01-01T12:00:00Z"},
                    "teams": {
                        "home": {"id": 1, "name": "Home"},
                        "away": {"id": 2, "name": "Away"},
                    },
                    "goals": {"home": None, "away": 0},
                }]
            }
            with patch("data_engine.requests.get", return_value=response):
                stored = engine.fetch_league_matches("PL", season=2025)

            self.assertEqual(stored, 0)
            self.assertEqual(engine.get_match_count("PL"), 0)

    def test_data_refresh_exposes_provider_error_returned_with_http_200(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "provider-error.db"
            data_engine._SUPABASE_URL_CACHE = None
            engine = data_engine.DataEngine(api_key="test", db_path=str(db_path))
            response = Mock(status_code=200)
            response.json.return_value = {
                "errors": {"access": "Your account is suspended"},
                "response": [],
            }
            with patch("data_engine.requests.get", return_value=response):
                stored = engine.fetch_league_matches("PL", season=2025)

            self.assertEqual(stored, 0)
            self.assertIn("suspended", engine.last_error)


class APIOrientationTests(unittest.TestCase):
    def test_live_statistics_are_mapped_by_team_id_not_response_order(self):
        api = APIFootball("test")
        api._rate_limit = lambda: None
        response = Mock(status_code=200)
        response.json.return_value = {
            "response": [
                {
                    "team": {"id": 2},
                    "statistics": [{"type": "Corner Kicks", "value": 7}],
                },
                {
                    "team": {"id": 1},
                    "statistics": [{"type": "Corner Kicks", "value": 3}],
                },
            ]
        }
        with patch("api_football.requests.get", return_value=response):
            stats = api.get_match_statistics(99, 1, 2)

        self.assertEqual(stats["corners_home"], 3.0)
        self.assertEqual(stats["corners_away"], 7.0)

    def test_present_null_red_card_fields_are_verified_zero_counts(self):
        api = APIFootball("test")
        api._rate_limit = lambda: None
        response = Mock(status_code=200)
        response.json.return_value = {
            "response": [
                {
                    "team": {"id": 1},
                    "statistics": [
                        {"type": "expected_goals", "value": "1.38"},
                        {"type": "Red Cards", "value": None},
                    ],
                },
                {
                    "team": {"id": 2},
                    "statistics": [
                        {"type": "expected_goals", "value": "0.52"},
                        {"type": "Red Cards", "value": None},
                    ],
                },
            ]
        }

        with patch("api_football.requests.get", return_value=response):
            stats = api.get_match_statistics(99, 1, 2)

        self.assertEqual(stats["red_cards_home"], 0)
        self.assertEqual(stats["red_cards_away"], 0)
        self.assertEqual(stats["xg_home"], 1.38)
        self.assertEqual(stats["xg_away"], 0.52)

    def test_fractional_team_match_counts_are_rejected_not_truncated(self):
        api = APIFootball("test")
        api._rate_limit = lambda: None
        response = Mock(status_code=200)
        response.json.return_value = {
            "response": {
                "team": {"name": "Home"},
                "fixtures": {"played": {"home": 10.5, "away": 10, "total": 20}},
                "goals": {"for": {"average": {}}, "against": {"average": {}}},
                "clean_sheet": {"home": 3, "away": 2},
                "failed_to_score": {"home": 2, "away": 3},
            }
        }

        with patch("api_football.requests.get", return_value=response):
            stats = api.get_team_statistics(1, 39, 2025)

        self.assertIsNone(stats)
        self.assertIn("invalid count aggregates", api.last_error)


class CLVTrackerTests(unittest.TestCase):
    def test_quote_provenance_order_settlement_and_statistics(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = CLVTracker(str(Path(tmp) / "clv.db"))
            now = datetime.now(timezone.utc)
            opening_time = now - timedelta(minutes=1)
            kickoff_time = now + timedelta(minutes=10)
            prediction_id = tracker.record_prediction(
                10,
                "Home",
                "Away",
                "BTTS",
                "YES",
                2.0,
                55.0,
                bookmaker="Book A",
                quote_source="API",
                fixture_kickoff=kickoff_time,
                quoted_at=opening_time,
                model_version="test-model",
                policy_version="test-policy",
            )
            with self.assertRaises(ValueError):
                tracker.update_closing_odds(
                    prediction_id,
                    1.8,
                    bookmaker="Book A",
                    quote_source="API",
                    quoted_at=opening_time - timedelta(minutes=1),
                )
            tracker.update_closing_odds(
                prediction_id,
                1.8,
                bookmaker="Book A",
                quote_source="API",
                quoted_at=now,
            )
            with self.assertRaisesRegex(ValueError, "immutable"):
                tracker.update_closing_odds(
                    prediction_id,
                    1.7,
                    bookmaker="Book A",
                    quote_source="API",
                    quoted_at=now + timedelta(seconds=1),
                )
            causal_now = datetime.now(timezone.utc)
            with closing(sqlite3.connect(tracker.db_path)) as connection:
                connection.execute(
                    '''
                    UPDATE predictions
                    SET quoted_at = ?, created_at = ?, closing_quoted_at = ?,
                        fixture_kickoff = ?
                    WHERE id = ?
                    ''',
                    (
                        (causal_now - timedelta(minutes=30)).isoformat(),
                        (causal_now - timedelta(minutes=29)).isoformat(),
                        (causal_now - timedelta(minutes=11)).isoformat(),
                        (causal_now - timedelta(minutes=10)).isoformat(),
                        prediction_id,
                    ),
                )
                connection.commit()
            tracker.settle_prediction(prediction_id, "Won", 2, 1)
            with self.assertRaises(ValueError):
                tracker.settle_prediction(prediction_id, "Lost", 2, 1)

            stats = tracker.get_clv_statistics(
                days=10000,
                model_version="test-model",
                policy_version="test-policy",
            )
            self.assertEqual(stats["total_bets"], 1)
            self.assertEqual(stats["clv_bets"], 1)
            self.assertAlmostEqual(stats["avg_clv"], 11.11, places=2)
            self.assertEqual(stats["roi"], 100.0)

    def test_opening_quote_requires_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = CLVTracker(str(Path(tmp) / "clv.db"))
            with self.assertRaises(ValueError):
                tracker.record_prediction(
                    10,
                    "Home",
                    "Away",
                    "BTTS",
                    "YES",
                    2.0,
                    55.0,
                    bookmaker="",
                    quote_source="API",
                    fixture_kickoff=datetime.now(timezone.utc) + timedelta(minutes=10),
                    model_version="test-model",
                    policy_version="test-policy",
                )

    def test_closing_quote_must_be_in_pre_kickoff_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = CLVTracker(str(Path(tmp) / "clv.db"))
            now = datetime.now(timezone.utc)
            prediction_id = tracker.record_prediction(
                10,
                "Home",
                "Away",
                "BTTS",
                "YES",
                2.0,
                55.0,
                bookmaker="Book A",
                quote_source="API",
                fixture_kickoff=now + timedelta(hours=1),
                quoted_at=now,
                model_version="test-model",
                policy_version="test-policy",
            )

            with self.assertRaises(ValueError):
                tracker.update_closing_odds(
                    prediction_id,
                    1.9,
                    bookmaker="Book A",
                    quote_source="API",
                    quoted_at=now,
                )

    def test_stale_opening_quote_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = CLVTracker(str(Path(tmp) / "clv.db"))
            now = datetime.now(timezone.utc)

            with self.assertRaises(ValueError):
                tracker.record_prediction(
                    10,
                    "Home",
                    "Away",
                    "BTTS",
                    "YES",
                    2.0,
                    55.0,
                    bookmaker="Book A",
                    quote_source="API",
                    fixture_kickoff=now + timedelta(hours=4),
                    # Contract change 23.10.2026: three hours of provider age are allowed;
                    # since 29.10.2026 twelve hours, since 30.10.2026 24 hours.
                    quoted_at=now - timedelta(hours=24, minutes=1),
                    model_version="test-model",
                    policy_version="test-policy",
                )

    def test_future_closing_quote_and_boolean_score_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = CLVTracker(str(Path(tmp) / "clv.db"))
            now = datetime.now(timezone.utc)
            prediction_id = tracker.record_prediction(
                1,
                "Home",
                "Away",
                "BTTS",
                "Yes",
                2.0,
                60.0,
                bookmaker="Book",
                quote_source="API",
                fixture_kickoff=now + timedelta(minutes=10),
                quoted_at=now,
                model_version="test-model",
                policy_version="test-policy",
            )

            with self.assertRaises(ValueError):
                tracker.update_closing_odds(
                    prediction_id,
                    1.9,
                    bookmaker="Book",
                    quote_source="API",
                    quoted_at=now + timedelta(minutes=5),
                )
            with self.assertRaises(ValueError):
                tracker.settle_prediction(prediction_id, "Won", True, 0)

    def test_closing_quote_must_use_same_bookmaker_and_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = CLVTracker(str(Path(tmp) / "clv.db"))
            now = datetime.now(timezone.utc)
            prediction_id = tracker.record_prediction(
                1,
                "Home",
                "Away",
                "BTTS",
                "Yes",
                2.0,
                60.0,
                bookmaker="Book A",
                quote_source="API A",
                fixture_kickoff=now + timedelta(minutes=10),
                quoted_at=now,
                model_version="test-model",
                policy_version="test-policy",
            )

            with self.assertRaises(ValueError):
                tracker.update_closing_odds(
                    prediction_id,
                    1.9,
                    bookmaker="Book B",
                    quote_source="API A",
                    quoted_at=now + timedelta(seconds=1),
                )


class RedCardModelTests(unittest.TestCase):
    def test_minute_93_has_deterministic_current_result(self):
        prediction = RedCardImpactPredictor().predict(
            minute=93,
            home_goals=2,
            away_goals=1,
            red_card_team="home",
        )

        self.assertEqual(prediction.next_goal_probability, 0.0)
        self.assertEqual(prediction.no_more_goals, 1.0)
        self.assertAlmostEqual(prediction.red_team_wins, 1.0)
        self.assertAlmostEqual(prediction.draw, 0.0)
        self.assertAlmostEqual(prediction.opponent_wins, 0.0)
        self.assertFalse(prediction.calibrated)
        self.assertFalse(prediction.actionable)

    def test_red_card_model_rejects_extra_time_and_boolean_scores(self):
        predictor = RedCardImpactPredictor()

        with self.assertRaises(ValueError):
            predictor.predict(94, 1, 1, "home")
        with self.assertRaises(ValueError):
            predictor.predict(45, True, 1, "home")

    def test_implausible_live_xg_is_not_used_as_evidence(self):
        prediction = RedCardImpactPredictor().predict(
            45,
            1,
            0,
            "away",
            live_stats={"xg_home": 25.0, "xg_away": 0.2},
        )

        self.assertEqual(prediction.data_quality, "LIMITED")
        self.assertFalse(prediction.calibrated)

    def test_context_effects_fail_closed_without_priors(self):
        # Ohne Priors und ohne Kartenminute greifen nur die historisch
        # kalibrierten Spielstands-Faktoren (der Spielstand ist immer
        # bekannt); Staerke- und Minuten-Layer bleiben inaktiv.
        effects = RedCardImpactPredictor.context_adjusted_effects(
            "home", 1, 1, 60
        )

        base = RedCardImpactPredictor.RED_CARD_EFFECTS
        level_boost, level_penalty = (
            RedCardImpactPredictor.SCORE_STATE_ADJUSTMENTS[0]
        )
        self.assertAlmostEqual(
            effects["opponent_boost"], base["opponent_boost"] * level_boost
        )
        self.assertAlmostEqual(
            effects["red_team_penalty"], base["red_team_penalty"] * level_penalty
        )
        self.assertTrue(effects["context_used"])
        self.assertIsNone(effects["strength_ratio"])
        self.assertNotIn("strength damping", " ".join(effects["adjustments"]))
        self.assertNotIn("fatigue ramp", " ".join(effects["adjustments"]))
        self.assertNotIn("shock phase", " ".join(effects["adjustments"]))

    def test_stronger_red_team_is_penalized_less(self):
        base = RedCardImpactPredictor.context_adjusted_effects(
            "home", 0, 0, 30, prior_home_goals=1.3, prior_away_goals=1.3
        )
        stronger = RedCardImpactPredictor.context_adjusted_effects(
            "home", 0, 0, 30, prior_home_goals=2.6, prior_away_goals=0.9
        )

        self.assertGreater(stronger["red_team_penalty"], base["red_team_penalty"])
        self.assertLess(stronger["opponent_boost"], base["opponent_boost"])
        self.assertAlmostEqual(stronger["strength_ratio"], 2.6 / 0.9)
        self.assertTrue(stronger["context_used"])

    def test_leading_red_team_concedes_more_attacks_less(self):
        # Historie (1.132 Faelle): Fuehrendes 10-Mann-Team kassiert MEHR
        # (der Gegner wirft alles nach vorne), trifft selbst aber seltener.
        # Ausgeglichene Priors, damit nur der Spielstands-Effekt wirkt.
        effects = RedCardImpactPredictor.context_adjusted_effects(
            "home", 2, 0, 55, prior_home_goals=1.2, prior_away_goals=1.2
        )

        self.assertEqual(effects["goal_diff_red_team"], 2)
        self.assertGreater(
            effects["opponent_boost"],
            RedCardImpactPredictor.RED_CARD_EFFECTS["opponent_boost"],
        )
        self.assertLess(
            effects["red_team_penalty"],
            RedCardImpactPredictor.RED_CARD_EFFECTS["red_team_penalty"],
        )

    def test_trailing_red_team_opens_game(self):
        effects = RedCardImpactPredictor.context_adjusted_effects(
            "away", 2, 1, 60
        )

        self.assertEqual(effects["goal_diff_red_team"], -1)
        self.assertGreater(
            effects["opponent_boost"],
            RedCardImpactPredictor.RED_CARD_EFFECTS["opponent_boost"],
        )

    def test_late_escalation_raises_opponent_rate(self):
        # Historie: Fuehrt das 10-Mann-Team ab Minute 75 noch, eskaliert
        # der Gegner (3.70 vs 3.14 Baseline) statt dass das Spiel einschlaeft.
        mid = RedCardImpactPredictor.context_adjusted_effects(
            "home", 1, 0, 60
        )
        late = RedCardImpactPredictor.context_adjusted_effects(
            "home", 1, 0, 80
        )

        self.assertGreater(late["opponent_boost"], mid["opponent_boost"])

    def test_effects_stay_inside_documented_ranges(self):
        extreme = RedCardImpactPredictor.context_adjusted_effects(
            "home", 0, 5, 88, prior_home_goals=9.9, prior_away_goals=0.1
        )

        lo_b, hi_b = RedCardImpactPredictor.BOOST_RANGE
        lo_p, hi_p = RedCardImpactPredictor.PENALTY_RANGE
        self.assertGreaterEqual(extreme["opponent_boost"], lo_b)
        self.assertLessEqual(extreme["opponent_boost"], hi_b)
        self.assertGreaterEqual(extreme["red_team_penalty"], lo_p)
        self.assertLessEqual(extreme["red_team_penalty"], hi_p)

    def test_prediction_carries_context_audit_trail(self):
        prediction = RedCardImpactPredictor().predict(
            minute=55,
            home_goals=2,
            away_goals=0,
            red_card_team="home",
            prior_home_goals=1.6,
            prior_away_goals=1.2,
        )

        self.assertIsNotNone(prediction.context_effects)
        self.assertTrue(prediction.context_effects["context_used"])
        self.assertEqual(prediction.context_effects["goal_diff_red_team"], 2)

    def test_prediction_without_priors_uses_only_history_layers(self):
        # Ohne Priors/Minuten-Input greifen nur die historisch kalibrierten
        # Spielstands-Faktoren; Staerke- und Zeit-Layer bleiben aus.
        prediction = RedCardImpactPredictor().predict(
            minute=60, home_goals=1, away_goals=1, red_card_team="home",
        )

        self.assertTrue(prediction.context_effects["context_used"])
        self.assertIsNone(prediction.context_effects["strength_ratio"])
        self.assertIsNone(prediction.context_effects["minutes_since_card"])

    def test_shock_phase_damps_red_attack_right_after_card(self):
        # Historie: In den ersten 10 Minuten nach Rot ist der 10-Mann-Angriff
        # am schwächsten (0.52/100min = x0.75) — Reorganisation, nicht Ermuedung.
        effects = RedCardImpactPredictor.context_adjusted_effects(
            "home", 0, 0, 40, red_card_minute=36
        )

        self.assertEqual(effects["minutes_since_card"], 4)
        self.assertIn("shock phase", " ".join(effects["adjustments"]))
        base_penalty = (
            RedCardImpactPredictor.RED_CARD_EFFECTS["red_team_penalty"]
            * RedCardImpactPredictor.SCORE_STATE_ADJUSTMENTS[0][1]
        )
        self.assertLess(effects["red_team_penalty"], base_penalty)

    def test_fatigue_ramp_grows_with_minutes_since_card(self):
        # Boost-Rampe waechst zwischen Minute 20 und 30 seit der Karte;
        # der 10-Mann-Angriff erholt sich nach der Schockphase ueber die
        # Baseline (Plateau, Historie 0.79-0.86/100min).
        shock = RedCardImpactPredictor.context_adjusted_effects(
            "home", 0, 0, 44, red_card_minute=36  # 8 min: Schockphase
        )
        fresh = RedCardImpactPredictor.context_adjusted_effects(
            "home", 0, 0, 57, red_card_minute=36  # 21 min: Rampe startet
        )
        tired = RedCardImpactPredictor.context_adjusted_effects(
            "home", 0, 0, 82, red_card_minute=36  # 46 min: volles Plateau
        )

        self.assertEqual(shock["minutes_since_card"], 8)
        self.assertEqual(tired["minutes_since_card"], 46)
        self.assertGreater(tired["opponent_boost"], fresh["opponent_boost"])
        self.assertGreater(
            fresh["red_team_penalty"], shock["red_team_penalty"]
        )
        self.assertAlmostEqual(
            fresh["red_team_penalty"], tired["red_team_penalty"], places=6
        )

    def test_fatigue_ramp_caps_at_full_exhaustion(self):
        full = RedCardImpactPredictor.context_adjusted_effects(
            "home", 0, 0, 81, red_card_minute=36  # exactly 45 min
        )
        beyond = RedCardImpactPredictor.context_adjusted_effects(
            "home", 0, 0, 90, red_card_minute=30  # 60 min
        )

        self.assertAlmostEqual(
            full["opponent_boost"], beyond["opponent_boost"], places=6
        )
        self.assertAlmostEqual(
            beyond["opponent_boost"],
            RedCardImpactPredictor.RED_CARD_EFFECTS["opponent_boost"]
            * RedCardImpactPredictor.SCORE_STATE_ADJUSTMENTS[0][0]
            * (1 + RedCardImpactPredictor.FATIGUE_BOOST_GAIN),
            places=6,
        )

    def test_fatigue_ramp_fails_closed_without_card_minute(self):
        effects = RedCardImpactPredictor.context_adjusted_effects(
            "home", 0, 0, 80
        )

        self.assertIsNone(effects["minutes_since_card"])
        self.assertNotIn("fatigue ramp", " ".join(effects["adjustments"]))

    def test_fatigue_ramp_rejects_impossible_card_minute(self):
        # Karte "in der Zukunft" oder negativ -> kein Fatigue-Adjustment
        for bad_minute in (85, -3):
            effects = RedCardImpactPredictor.context_adjusted_effects(
                "home", 0, 0, 80, red_card_minute=bad_minute
            )
            self.assertIsNone(effects["minutes_since_card"])

    def test_prediction_carries_fatigue_in_audit_trail(self):
        prediction = RedCardImpactPredictor().predict(
            minute=82,
            home_goals=2,
            away_goals=0,
            red_card_team="home",
            red_card_minute=36,
        )

        self.assertEqual(prediction.context_effects["minutes_since_card"], 46)
        self.assertIn(
            "fatigue ramp", " ".join(prediction.context_effects["adjustments"])
        )


class UltraDataGateTests(unittest.TestCase):
    def test_missing_xg_and_prior_produces_no_probability(self):
        scanner = UltraLiveScanner(None, None)
        home_mean, away_mean, quality = scanner._remaining_goal_means(
            None,
            None,
            30,
        )

        self.assertIsNone(home_mean)
        self.assertIsNone(away_mean)
        self.assertEqual(quality, "INSUFFICIENT")

    def test_shots_are_not_used_as_synthetic_xg(self):
        class FakeAPI:
            @staticmethod
            def get_match_statistics(*args):
                return {"shots_home": 12, "shots_away": 8}

        scanner = UltraLiveScanner(None, FakeAPI())
        result = scanner.analyze_live_match_ultra({
            "fixture": {"id": 1, "status": {"elapsed": 45, "short": "HT"}},
            "teams": {
                "home": {"id": 10, "name": "Home"},
                "away": {"id": 20, "name": "Away"},
            },
            "goals": {"home": 0, "away": 0},
            "league": {"id": 39, "name": "Premier League"},
        })

        self.assertIsNone(result["btts_prob"])
        self.assertEqual(result["btts_confidence"], "INSUFFICIENT")
        self.assertFalse(result["calibrated"])
        self.assertFalse(result["actionable"])
        self.assertEqual(result["recommendation_type"], "EXPLORATORY_ESTIMATE")

    def test_missing_minute_and_boolean_identifiers_are_rejected(self):
        scanner = UltraLiveScanner(None, None)
        base = {
            "fixture": {"id": 1, "status": {"elapsed": None}},
            "teams": {
                "home": {"id": 10, "name": "Home"},
                "away": {"id": 20, "name": "Away"},
            },
            "goals": {"home": 0, "away": 0},
            "league": {"id": 39, "name": "Premier League"},
        }
        self.assertIsNone(scanner.analyze_live_match_ultra(base))

        base["fixture"]["status"]["elapsed"] = 20
        base["teams"]["home"]["id"] = True
        self.assertIsNone(scanner.analyze_live_match_ultra(base))

    def test_remaining_goal_markets_match_poisson_identities(self):
        scanner = UltraLiveScanner(None, None)
        home_mean, away_mean, quality = scanner._remaining_goal_means(
            1.0,
            0.8,
            60,
            1.5,
            1.2,
        )

        result = scanner._calculate_remaining_goal_markets(
            1.0,
            0.8,
            60,
            1.5,
            1.2,
        )

        total_mean = home_mean + away_mean
        self.assertEqual(quality, "MEDIUM")
        self.assertAlmostEqual(
            result["over_0_5_probability"],
            round((1.0 - math.exp(-total_mean)) * 100.0, 1),
        )
        self.assertAlmostEqual(
            result["home_scores_probability"],
            round((1.0 - math.exp(-home_mean)) * 100.0, 1),
        )
        self.assertAlmostEqual(
            result["away_scores_probability"],
            round((1.0 - math.exp(-away_mean)) * 100.0, 1),
        )
        self.assertAlmostEqual(
            result["over_0_5_probability"] + result["under_0_5_probability"],
            100.0,
        )

    def test_single_red_card_adjusts_remaining_rates_in_correct_direction(self):
        scanner = UltraLiveScanner(None, None)
        base_home, base_away, _ = scanner._remaining_goal_means(
            1.0,
            0.8,
            60,
            1.5,
            1.2,
        )
        red_card_state = scanner._red_card_state({
            "red_cards_home": 1,
            "red_cards_away": 0,
        })
        adjusted_home, adjusted_away, quality = scanner._remaining_goal_means(
            1.0,
            0.8,
            60,
            1.5,
            1.2,
            red_card_state,
        )

        self.assertEqual(red_card_state["status"], "HOME_DISMISSED_ADJUSTED")
        self.assertEqual(red_card_state["away_count"], 0)
        self.assertIsNone(red_card_state["inferred_zero_side"])
        self.assertTrue(red_card_state["applied"])
        self.assertEqual(quality, "MEDIUM")
        self.assertLess(adjusted_home, base_home)
        self.assertGreater(adjusted_away, base_away)

    def test_missing_red_card_fields_cannot_keep_strict_data_quality(self):
        scanner = UltraLiveScanner(None, None)
        red_card_state = scanner._red_card_state({})

        _, _, quality = scanner._remaining_goal_means(
            1.0,
            0.8,
            60,
            1.5,
            1.2,
            red_card_state,
        )

        self.assertEqual(red_card_state["status"], "UNAVAILABLE")
        self.assertEqual(quality, "LOW")

    def test_incomplete_red_card_state_blocks_remaining_goal_output(self):
        scanner = UltraLiveScanner(None, None)
        red_card_state = scanner._red_card_state({
            "red_cards_home": 1,
            "red_cards_away": None,
        })

        result = scanner._calculate_remaining_goal_markets(
            1.0,
            0.8,
            60,
            1.5,
            1.2,
            red_card_state,
        )

        self.assertEqual(red_card_state["status"], "INCOMPLETE_DISMISSAL_STATE")
        self.assertFalse(red_card_state["supported"])
        self.assertEqual(result["data_quality"], "INSUFFICIENT")

    def test_complex_red_card_state_blocks_remaining_goal_output(self):
        scanner = UltraLiveScanner(None, None)
        red_card_state = scanner._red_card_state({
            "red_cards_home": 1,
            "red_cards_away": 1,
        })

        result = scanner._calculate_remaining_goal_markets(
            1.0,
            0.8,
            60,
            1.5,
            1.2,
            red_card_state,
        )

        self.assertFalse(red_card_state["supported"])
        self.assertEqual(result["data_quality"], "INSUFFICIENT")
        self.assertIsNone(result["over_0_5_probability"])

    def test_live_analysis_exposes_core_markets_and_red_card_state(self):
        class FakeEngine:
            LEAGUES_CONFIG = {"PL": 39}

        class FakeAnalyzer:
            engine = FakeEngine()

            @staticmethod
            def analyze_match(*args):
                return {
                    "details": {
                        "expected_home_goals": 1.5,
                        "expected_away_goals": 1.2,
                    }
                }

        class FakeAPI:
            @staticmethod
            def get_match_statistics(*args):
                return {
                    "xg_home": 1.0,
                    "xg_away": 0.8,
                    "red_cards_home": 0,
                    "red_cards_away": 1,
                }

        result = UltraLiveScanner(FakeAnalyzer(), FakeAPI()).analyze_live_match_ultra({
            "fixture": {"id": 1, "status": {"elapsed": 60, "short": "2H"}},
            "teams": {
                "home": {"id": 10, "name": "Home"},
                "away": {"id": 20, "name": "Away"},
            },
            "goals": {"home": 1, "away": 0},
            "league": {"id": 39, "name": "Premier League"},
        })

        self.assertEqual(result["live_data_quality"], "MEDIUM")
        self.assertEqual(result["red_cards"]["status"], "AWAY_DISMISSED_ADJUSTED")
        self.assertIsNotNone(result["remaining_goals"]["over_0_5_probability"])
        self.assertIsNotNone(result["remaining_goals"]["home_scores_probability"])
        self.assertFalse(result["calibrated"])
        self.assertFalse(result["actionable"])


class CrossSportMathTests(unittest.TestCase):
    def test_cricket_decimal_over_notation_counts_balls(self):
        scanner = CricketScanner.__new__(CricketScanner)
        run_rate = scanner._calculate_run_rate({
            "team1Score": {"inngs1": {"runs": 102, "overs": 8.3}},
            "team2Score": {},
        })

        self.assertEqual(run_rate, 12.0)

    def test_cricket_over_notation_rejects_sixth_ball_and_uses_five_balls(self):
        scanner = CricketScanner.__new__(CricketScanner)

        valid = scanner._calculate_run_rate({
            "team1Score": {"inngs1": {"runs": 65, "overs": 10.5}},
            "team2Score": {},
        })
        invalid = scanner._calculate_run_rate({
            "team1Score": {"inngs1": {"runs": 66, "overs": 10.6}},
            "team2Score": {},
        })

        self.assertEqual(valid, 6.0)
        self.assertIsNone(invalid)

    def test_cricket_uses_provider_innings_id_for_follow_on_order(self):
        scanner = CricketScanner.__new__(CricketScanner)
        match_score = {
            "team1Score": {
                "inngs1": {"inningsId": 1, "runs": 250, "wickets": 10, "overs": 80},
                "inngs2": {"inningsId": 4, "runs": 42, "wickets": 1, "overs": 10.3},
            },
            "team2Score": {
                "inngs1": {"inningsId": 2, "runs": 120, "wickets": 10, "overs": 45},
                "inngs2": {"inningsId": 3, "runs": 180, "wickets": 10, "overs": 55},
            },
        }

        current = scanner._select_current_innings(match_score)

        self.assertEqual(current["team"], "team1")
        self.assertEqual(current["innings_number"], 2)
        self.assertEqual(scanner._get_current_over(match_score), 10.3)
        self.assertEqual(scanner._calculate_run_rate(match_score), 4.0)

    def test_cricket_refuses_ambiguous_second_innings_without_provider_order(self):
        scanner = CricketScanner.__new__(CricketScanner)
        match_score = {
            "team1Score": {
                "inngs1": {"runs": 250, "wickets": 10, "overs": 80},
                "inngs2": {"runs": 42, "wickets": 1, "overs": 10.3},
            },
            "team2Score": {
                "inngs1": {"runs": 120, "wickets": 10, "overs": 45},
                "inngs2": {"runs": 180, "wickets": 10, "overs": 55},
            },
        }

        self.assertIsNone(scanner._select_current_innings(match_score))
        self.assertIsNone(scanner._determine_batting_team(match_score))
        self.assertIsNone(scanner._calculate_run_rate(match_score))

    def test_cricket_parser_exposes_current_innings_score(self):
        scanner = CricketScanner.__new__(CricketScanner)
        parsed = scanner._parse_match({
            "matchInfo": {
                "matchId": 17,
                "matchFormat": "ODI",
                "seriesName": "Test Series",
                "team1": {"teamName": "Alpha"},
                "team2": {"teamName": "Beta"},
                "status": "Beta need 50 runs",
            },
            "matchScore": {
                "team1Score": {
                    "inngs1": {"inningsId": 1, "runs": 240, "wickets": 10, "overs": 50},
                },
                "team2Score": {
                    "inngs1": {"inningsId": 2, "runs": 191, "wickets": 4, "overs": 40.2},
                },
            },
        })

        self.assertEqual(parsed["batting_team_name"], "Beta")
        self.assertEqual(parsed["current_runs"], 191)
        self.assertEqual(parsed["current_wickets"], 4)
        self.assertEqual(parsed["current_over"], 40.2)
        self.assertEqual(parsed["run_rate"], 4.74)

    def test_cricket_parser_rejects_missing_or_duplicate_team_identity(self):
        scanner = CricketScanner.__new__(CricketScanner)
        base = {
            "matchInfo": {
                "matchId": 17,
                "team1": {"teamName": "Alpha"},
                "team2": {"teamName": "Alpha"},
            },
            "matchScore": {},
        }

        self.assertIsNone(scanner._parse_match(base))

    def test_cricket_alternative_parser_uses_last_documented_score_entry(self):
        scanner = CricketScanner.__new__(CricketScanner)
        parsed = scanner._parse_match_alternative({
            "id": "match-17",
            "name": "Alpha vs Beta",
            "matchType": "t20",
            "teams": ["Alpha", "Beta"],
            "status": "Beta Innings",
            "score": [
                {"r": 150, "w": 8, "o": 20, "inning": "Alpha Inning 1"},
                {"r": 90, "w": 3, "o": 12, "inning": "Beta Inning 1"},
            ],
        })

        self.assertEqual(parsed["batting_team"], "team2")
        self.assertEqual(parsed["current_runs"], 90)
        self.assertEqual(parsed["current_wickets"], 3)
        self.assertEqual(parsed["run_rate"], 7.5)

    def test_cricket_falls_back_after_invalid_primary_payload(self):
        scanner = CricketScanner.__new__(CricketScanner)
        scanner.last_error = None
        scanner.rapidapi_key = "rapid"
        scanner.cricket_api_key = "cricket"
        scanner.cricbuzz_base = "https://cricbuzz.test"
        scanner.public_api = "https://cricketdata.test"
        scanner.headers = {"X-RapidAPI-Key": "rapid"}
        primary = Mock(status_code=200)
        primary.json.return_value = {"typeMatches": "invalid"}
        fallback = Mock(status_code=200)
        fallback.json.return_value = {
            "data": [{
                "id": "match-1",
                "teams": ["Alpha", "Beta"],
                "matchStarted": True,
                "matchEnded": False,
                "score": [],
            }],
        }

        with patch(
            "scanners.cricket_scanner.requests.get",
            side_effect=[primary, fallback],
        ) as get:
            matches = scanner.get_live_matches()

        self.assertEqual(get.call_count, 2)
        self.assertEqual(matches[0]["source"], "CricketData")
        self.assertIsNone(scanner.last_error)

    def test_basketball_projection_rejects_hockey_and_invalid_clocks(self):
        scanner = BasketballScanner.__new__(BasketballScanner)

        self.assertIsNone(scanner._clock_minutes_remaining("PT8M75S"))
        self.assertIsNone(scanner._clock_minutes_remaining("PT1..2S"))
        self.assertIsNone(scanner.calculate_scoring_projection({
            "league": "NHL",
            "period": 2,
            "home_score": 2,
            "away_score": 1,
            "game_clock": "10:00",
        }))
        self.assertIsNone(scanner.calculate_scoring_projection({
            "league": "NBA",
            "period": 2,
            "home_score": 52.5,
            "away_score": 50,
            "game_clock": "10:00",
        }))

    def test_basketball_parsers_reject_malformed_nested_teams(self):
        scanner = BasketballScanner.__new__(BasketballScanner)

        self.assertIsNone(scanner._parse_nba_game({
            "gameId": "1",
            "homeTeam": [],
            "awayTeam": {},
            "period": 1,
            "gameClock": "PT10M00S",
        }))
        self.assertIsNone(scanner._parse_nhl_game({
            "id": 1,
            "homeTeam": None,
            "awayTeam": {},
            "period": 1,
            "clock": {"timeRemaining": "10:00"},
        }))

    def test_nba_falls_back_to_espn_live_scoreboard(self):
        scanner = BasketballScanner.__new__(BasketballScanner)
        scanner.nba_live_url = "https://cdn.nba.test/scoreboard"
        scanner.espn_nba_url = "https://espn.test/scoreboard"
        scanner.nba_headers = {"User-Agent": "test"}
        scanner.errors = {}
        primary = Mock(status_code=403)
        fallback = Mock(status_code=200)
        fallback.json.return_value = {
            "events": [{
                "id": "event-1",
                "competitions": [{
                    "id": "game-1",
                    "status": {
                        "period": 2,
                        "displayClock": "04:30",
                        "type": {"state": "in", "detail": "2nd Quarter"},
                    },
                    "venue": {"fullName": "Test Arena"},
                    "competitors": [
                        {
                            "homeAway": "home",
                            "score": "48",
                            "team": {"abbreviation": "AAA"},
                        },
                        {
                            "homeAway": "away",
                            "score": "45",
                            "team": {"abbreviation": "BBB"},
                        },
                    ],
                }],
            }],
        }

        with patch(
            "scanners.basketball_scanner.requests.get",
            side_effect=[primary, fallback],
        ) as get:
            games = scanner.get_live_nba_games()

        self.assertEqual(get.call_count, 2)
        self.assertEqual(games[0]["source"], "ESPN")
        self.assertEqual(games[0]["home_score"], 48)
        self.assertNotIn("nba", scanner.errors)

    def test_euroleague_live_scan_uses_schedule_and_header_contracts(self):
        scanner = BasketballScanner.__new__(BasketballScanner)
        scanner.euroleague_api_base = "https://live.euroleague.test/api"
        scanner.euroleague_games_base = "https://api-live.euroleague.test/v2"
        scanner.errors = {}
        schedule = Mock(status_code=200)
        schedule.json.return_value = {
            "data": [{
                "gameCode": 7,
                "utcDate": datetime.now(timezone.utc).isoformat(),
            }],
        }
        header = Mock(status_code=200)
        header.json.return_value = {
            "Live": True,
            "TeamA": "Alpha",
            "TeamB": "Beta",
            "ScoreA": "51",
            "ScoreB": "49",
            "Quarter": "Q3",
            "RemainingPartialTime": "08:12",
            "Stadium": "Test Arena",
        }

        with patch(
            "scanners.basketball_scanner.requests.get",
            side_effect=[schedule, header],
        ) as get:
            games = scanner.get_live_euroleague_games()

        self.assertEqual(get.call_count, 2)
        self.assertEqual(games[0]["period"], 3)
        self.assertEqual(games[0]["home_score"], 51)
        self.assertEqual(games[0]["source"], "EuroLeague")
        self.assertNotIn("euroleague", scanner.errors)

    def test_euroleague_isolates_one_broken_live_header(self):
        scanner = BasketballScanner.__new__(BasketballScanner)
        scanner.euroleague_api_base = "https://live.euroleague.test/api"
        scanner.euroleague_games_base = "https://api-live.euroleague.test/v2"
        scanner.errors = {}
        now = datetime.now(timezone.utc).isoformat()
        schedule = Mock(status_code=200)
        schedule.json.return_value = {
            "data": [
                {"gameCode": 7, "utcDate": now},
                {"gameCode": 8, "utcDate": now},
            ],
        }
        broken = Mock(status_code=200)
        broken.json.side_effect = ValueError("bad json")
        healthy = Mock(status_code=200)
        healthy.json.return_value = {
            "Live": True,
            "TeamA": "Alpha",
            "TeamB": "Beta",
            "ScoreA": "51",
            "ScoreB": "49",
            "Quarter": "3rd quarter",
            "RemainingPartialTime": "08:12",
        }

        with patch(
            "scanners.basketball_scanner.requests.get",
            side_effect=[schedule, broken, healthy],
        ):
            games = scanner.get_live_euroleague_games()

        self.assertEqual(len(games), 1)
        self.assertEqual(games[0]["game_id"], 8)
        self.assertIn("Game 7", scanner.errors["euroleague"])

    def test_euroleague_season_and_candidate_window_are_time_aware(self):
        self.assertEqual(
            BasketballScanner._euroleague_season_code(
                datetime(2026, 2, 1, tzinfo=timezone.utc)
            ),
            "E2025",
        )
        self.assertEqual(
            BasketballScanner._euroleague_season_code(
                datetime(2026, 9, 1, tzinfo=timezone.utc)
            ),
            "E2026",
        )
        now = datetime(2026, 1, 7, 20, tzinfo=timezone.utc)
        nearby = BasketballScanner._nearby_euroleague_games(
            [
                {"gameCode": 1, "utcDate": "2026-01-07T18:30:00Z"},
                {"gameCode": 2, "utcDate": "2026-01-06T18:30:00Z"},
                {"gameCode": 3, "utcDate": "invalid"},
            ],
            now=now,
        )

        self.assertEqual([game["gameCode"] for game in nearby], [1])

    def test_basketball_upcoming_scan_covers_every_selected_day(self):
        scanner = BasketballScanner()

        def event_at(starts_at, game_id):
            return {
                "id": str(game_id),
                "date": starts_at,
                "competitions": [{
                    "id": str(game_id),
                    "date": starts_at,
                    "status": {"type": {"state": "pre"}},
                    "competitors": [
                        {"homeAway": "home", "team": {"id": "10", "abbreviation": "BOS"}},
                        {"homeAway": "away", "team": {"id": "20", "abbreviation": "NYK"}},
                    ],
                }],
            }

        # ESPN returns a single American-date range, including the prior date
        # and games on either side of the requested Zürich date window.
        day_one = event_at("2030-01-01T03:00:00Z", 1)  # 22:00 New York on Dec 31.
        day_two = event_at("2030-01-02T19:00:00Z", 2)
        response = Mock(status_code=200, history=[])
        response.json.return_value = {"season": {"year": 2030}, "events": [
            event_at("2030-01-02T23:00:00Z", 3), day_two, day_one,
            event_at("2029-12-31T22:59:59Z", 4), day_one,
        ]}

        with patch(
            "scanners.basketball_scanner.requests.get",
            return_value=response,
        ) as get:
            games = scanner.get_upcoming_games(
                "NBA",
                date(2030, 1, 1),
                date(2030, 1, 2),
            )

        self.assertEqual([game["game_id"] for game in games], ["1", "2"])
        self.assertTrue(all(game["status"] == "upcoming" for game in games))
        self.assertTrue(all((game["home_team_id"], game["away_team_id"]) == ("10", "20") for game in games))
        get.assert_called_once()
        self.assertEqual(get.call_args.args, ("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",))
        self.assertEqual(
            get.call_args.kwargs["params"],
            {"dates": "20291231-20300102", "limit": 1000},
        )

    def test_euroleague_upcoming_scan_uses_official_schedule_shape(self):
        scanner = BasketballScanner.__new__(BasketballScanner)
        scanner.euroleague_games_base = "https://euroleague.test/v2"
        scanner.errors = {}
        response = Mock(status_code=200)
        response.json.return_value = {
            "data": [{
                "id": "game-7",
                "gameCode": 7,
                "played": False,
                "utcDate": "2030-01-03T19:30:00Z",
                "local": {"club": {"code": "BAR"}},
                "road": {"club": {"code": "OLY"}},
                "venue": {"name": "Test Arena"},
            }],
        }

        with patch(
            "scanners.basketball_scanner.requests.get",
            return_value=response,
        ) as get:
            games = scanner._get_upcoming_euroleague_games(
                date(2030, 1, 1),
                date(2030, 1, 7),
            )

        self.assertEqual(len(games), 1)
        self.assertEqual(games[0]["home_team"], "BAR")
        self.assertEqual(games[0]["away_team"], "OLY")
        self.assertEqual(games[0]["source"], "EuroLeague")
        self.assertIn("/seasons/E2029/games", get.call_args.args[0])

    def test_nhl_upcoming_scan_uses_official_week_schedule(self):
        scanner = BasketballScanner.__new__(BasketballScanner)
        scanner.nhl_schedule_base = "https://nhl.test/schedule"
        scanner.errors = {}
        response = Mock(status_code=200)
        response.json.return_value = {
            "gameWeek": [{
                "date": "2030-01-03",
                "games": [{
                    "id": 2030020001,
                    "gameState": "FUT",
                    "startTimeUTC": "2030-01-03T23:00:00Z",
                    "homeTeam": {"abbrev": "TOR"},
                    "awayTeam": {"abbrev": "MTL"},
                    "venue": {"default": "Test Arena"},
                }],
            }],
            "nextStartDate": "2030-01-10",
        }

        with patch(
            "scanners.basketball_scanner.requests.get",
            return_value=response,
        ) as get:
            games = scanner.get_upcoming_nhl_games(
                date(2030, 1, 1),
                date(2030, 1, 7),
            )

        self.assertEqual(len(games), 1)
        self.assertEqual(games[0]["away_team"], "MTL")
        self.assertEqual(games[0]["status"], "upcoming")
        self.assertEqual(
            get.call_args.args[0],
            "https://nhl.test/schedule/2030-01-01",
        )

    def test_cricket_upcoming_scan_filters_requested_window(self):
        scanner = CricketScanner.__new__(CricketScanner)
        scanner.rapidapi_key = "test"
        scanner.cricket_api_key = None
        scanner.cricbuzz_base = "https://cricbuzz.test"
        scanner.headers = {"X-RapidAPI-Key": "test"}
        scanner.last_error = None
        response = Mock(status_code=200)
        response.json.return_value = {
            "typeMatches": [{
                "seriesMatches": [{
                    "seriesAdWrapper": {
                        "matches": [
                            {
                                "matchInfo": {
                                    "matchId": 1,
                                    "startDate": 1893528000000,
                                    "state": "Preview",
                                    "team1": {"teamName": "Alpha"},
                                    "team2": {"teamName": "Beta"},
                                    "seriesName": "Test Series",
                                    "matchFormat": "T20",
                                }
                            },
                            {
                                "matchInfo": {
                                    "matchId": 2,
                                    "startDate": 1894737600000,
                                    "state": "Preview",
                                    "team1": {"teamName": "Gamma"},
                                    "team2": {"teamName": "Delta"},
                                }
                            },
                        ]
                    }
                }]
            }]
        }

        with patch(
            "scanners.cricket_scanner.requests.get",
            return_value=response,
        ):
            games = scanner.get_upcoming_matches(
                date(2030, 1, 1),
                date(2030, 1, 8),
            )

        self.assertEqual([game["match_id"] for game in games], [1])
        self.assertEqual(games[0]["status"], "upcoming")

    def test_live_card_model_rejects_fractional_provider_counts(self):
        result = CardPredictor().predict_cards(
            {"stats": {"yellow_cards_home": 1.5, "yellow_cards_away": 1}},
            45,
        )

        self.assertEqual(result["thresholds"], {})
        self.assertFalse(result["actionable"])

    def test_tennis_parser_rejects_fractional_set_scores(self):
        scanner = TennisScanner.__new__(TennisScanner)

        parsed = scanner._parse_match({
            "id": 1,
            "homeTeam": {"name": "Player A"},
            "awayTeam": {"name": "Player B"},
            "homeScore": {"current": 1.5},
            "awayScore": {"current": 1},
        })

        self.assertIsNone(parsed)

    def test_tennis_parser_uses_list_payload_without_statistics_request(self):
        scanner = TennisScanner.__new__(TennisScanner)
        scanner._get_serve_stats = Mock(side_effect=AssertionError("unexpected request"))

        parsed = scanner._parse_match({
            "id": 7,
            "tournament": {"name": "Bastad"},
            "groundType": "Red clay",
            "status": {"description": "2nd set"},
            "lastPeriod": "period2",
            "homeTeam": {"name": "Player A"},
            "awayTeam": {"name": "Player B"},
            "homeScore": {"current": 1, "point": "AD"},
            "awayScore": {"current": 0, "point": "40"},
        })

        self.assertEqual(parsed["status"], "2nd set")
        self.assertEqual(parsed["current_set"], "period2")
        self.assertEqual(parsed["point_score"], "AD-40")
        self.assertEqual(parsed["serve_stats"], {})
        scanner._get_serve_stats.assert_not_called()

    def test_tennis_falls_back_to_espn_without_inventing_point_score(self):
        scanner = TennisScanner.__new__(TennisScanner)
        scanner.sofascore_base = "https://sofa.test"
        scanner.headers = {"User-Agent": "test", "Accept": "application/json"}
        scanner.last_error = None
        blocked = Mock(status_code=403)
        atp = Mock(status_code=200)
        atp.json.return_value = {
            "events": [{
                "name": "Bastad",
                "groupings": [{
                    "competitions": [{
                        "id": "match-7",
                        "status": {
                            "period": 2,
                            "type": {"state": "in", "detail": "2nd set"},
                        },
                        "competitors": [
                            {
                                "homeAway": "home",
                                "athlete": {"displayName": "Player A"},
                                "linescores": [{"value": 6, "winner": True}],
                            },
                            {
                                "homeAway": "away",
                                "athlete": {"displayName": "Player B"},
                                "linescores": [{"value": 4, "winner": False}],
                            },
                        ],
                    }],
                }],
            }],
        }
        wta = Mock(status_code=200)
        wta.json.return_value = {"events": []}

        with patch(
            "scanners.tennis_scanner.requests.get",
            side_effect=[blocked, atp, wta],
        ) as get:
            matches = scanner.get_live_matches()

        self.assertEqual(get.call_count, 3)
        self.assertEqual(matches[0]["source"], "ESPN")
        self.assertEqual(matches[0]["player1_score"], 1)
        self.assertIsNone(matches[0]["point_score"])
        self.assertIsNone(scanner.last_error)

    def test_esports_history_uses_team_endpoint_and_filters_membership(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner.pandascore_base = "https://api.pandascore.co"
        scanner.headers = {"Authorization": "Bearer test"}
        scanner._stats_cache = {}
        scanner.errors = {}
        response = Mock(status_code=200)
        response.json.return_value = [
            {
                "id": 901,
                "status": "finished",
                "opponents": [{"opponent": {"id": 7}}, {"opponent": {"id": 8}}],
                "winner": {"id": 7},
            },
            {
                "id": 902,
                "status": "finished",
                "opponents": [{"opponent": {"id": 8}}, {"opponent": {"id": 9}}],
                "winner": {"id": 8},
            },
        ]

        with patch("scanners.esports_scanner.requests.get", return_value=response) as get:
            stats = scanner._get_team_stats(7, "cs2")

        self.assertEqual(stats["matches"], 1)
        self.assertEqual(stats["wins"], 1)
        self.assertEqual(get.call_args.args[0], "https://api.pandascore.co/teams/7/matches")

    def test_esports_rejects_invalid_identity_before_history_requests(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner._get_team_stats = Mock(side_effect=AssertionError("unexpected stats request"))
        scanner._get_team_history = Mock(side_effect=AssertionError("unexpected history request"))
        parsed = scanner._format_match({
            "id": 11,
            "opponents": [
                {"opponent": {"id": 7, "name": ""}},
                {"opponent": {"id": 8, "name": "Beta"}},
            ],
            "results": [
                {"team_id": 7, "score": 0},
                {"team_id": 8, "score": 0},
            ],
            "number_of_games": 3,
        }, "CS2")

        self.assertIsNone(parsed)
        scanner._get_team_stats.assert_not_called()

    def test_esports_running_scan_is_bounded_and_rejects_unknown_game(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner.api_key = "test"
        scanner.pandascore_base = "https://api.pandascore.co"
        scanner.headers = {"Authorization": "Bearer test"}
        scanner.errors = {}
        scanner._stats_cache = {}
        scanner._format_match = Mock(
            side_effect=lambda match, game, status="live": {"id": match["id"], "game": game}
        )
        response = Mock(status_code=200)
        response.json.return_value = [{"id": index} for index in range(10)]

        with patch("scanners.esports_scanner.requests.get", return_value=response) as get:
            matches = scanner.get_live_matches("cs2")

        self.assertEqual(len(matches), scanner.MAX_LIVE_MATCHES_PER_GAME)
        self.assertEqual(
            get.call_args.kwargs["params"]["per_page"],
            scanner.MAX_LIVE_MATCHES_PER_GAME,
        )

        with patch("scanners.esports_scanner.requests.get") as get:
            self.assertEqual(scanner.get_live_matches("unknown"), [])
        get.assert_not_called()

    def test_esports_upcoming_format_accepts_not_started_without_results(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner._get_team_stats = Mock(
            return_value={"win_rate": 60.0, "matches": 20, "wins": 12, "form": []}
        )
        scanner._get_team_history = Mock(return_value=[])
        parsed = scanner._format_match(
            {
                "id": 21,
                "status": "not_started",
                "begin_at": "2026-08-01T18:00:00Z",
                "opponents": [
                    {"opponent": {"id": 7, "name": "Alpha"}},
                    {"opponent": {"id": 8, "name": "Beta"}},
                ],
                "number_of_games": 3,
                "tournament": {"name": "Test Cup"},
            },
            "CS2",
            status="upcoming",
        )

        self.assertIsNotNone(parsed)
        self.assertEqual((parsed["team1_score"], parsed["team2_score"]), (0, 0))
        self.assertEqual(parsed["status"], "upcoming")
        self.assertEqual(parsed["begin_at"], "2026-08-01T18:00:00Z")
        self.assertEqual(parsed["tournament"], "Test Cup")

    def test_esports_format_rejects_mismatched_status(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner._get_team_stats = Mock(side_effect=AssertionError("no stats call"))
        scanner._get_team_history = Mock(side_effect=AssertionError("no history call"))
        payload = {
            "id": 22,
            "status": "not_started",
            "opponents": [
                {"opponent": {"id": 7, "name": "Alpha"}},
                {"opponent": {"id": 8, "name": "Beta"}},
            ],
            "number_of_games": 3,
        }
        self.assertIsNone(scanner._format_match(payload, "CS2", status="live"))
        payload["status"] = "running"
        self.assertIsNone(scanner._format_match(payload, "CS2", status="upcoming"))
        payload["status"] = "finished"
        self.assertIsNone(scanner._format_match(payload, "CS2", status="upcoming"))

    def test_esports_upcoming_scan_uses_upcoming_endpoint_and_limit(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner.api_key = "test"
        scanner.pandascore_base = "https://api.pandascore.co"
        scanner.headers = {"Authorization": "Bearer test"}
        scanner.errors = {}
        scanner._stats_cache = {}
        scanner._format_match = Mock(
            side_effect=lambda match, game, status="live": {
                "id": match["id"],
                "status": status,
            }
        )
        response = Mock(status_code=200)
        response.json.return_value = [{"id": index} for index in range(10)]

        with patch("scanners.esports_scanner.requests.get", return_value=response) as get:
            matches = scanner.get_upcoming_matches("cs2")

        self.assertEqual(len(matches), scanner.MAX_UPCOMING_MATCHES_PER_GAME)
        self.assertTrue(get.call_args.args[0].endswith("/matches/upcoming"))
        self.assertEqual(
            get.call_args.kwargs["params"]["per_page"],
            scanner.MAX_UPCOMING_MATCHES_PER_GAME,
        )

    def test_esports_finished_result_binds_opponents_score_and_termination(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner.api_key = "test"
        scanner.pandascore_base = "https://api.pandascore.co"
        scanner.headers = {"Authorization": "Bearer test"}
        scanner.errors = {}
        response = Mock(status_code=200)
        response.json.return_value = {
            "id": 55,
            "status": "finished",
            "forfeit": False,
            "opponents": [
                {"opponent": {"id": 7, "name": "Alpha"}},
                {"opponent": {"id": 8, "name": "Beta"}},
            ],
            "winner": {"id": 8},
            "results": [
                {"team_id": 7, "score": 1},
                {"team_id": 8, "score": 2},
            ],
        }

        with patch("scanners.esports_scanner.requests.get", return_value=response):
            result = scanner.get_match_result(55)

        self.assertEqual(
            result,
            {
                "winner_team_id": 8,
                "team1_id": 7,
                "team2_id": 8,
                "score1": 1,
                "score2": 2,
                "termination": "normal",
            },
        )
        response.json.return_value.pop("forfeit")
        with patch("scanners.esports_scanner.requests.get", return_value=response):
            self.assertIsNone(scanner.get_match_result(55))

    def test_esports_result_rejects_ambiguous_payloads_and_proves_voids(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner.api_key = "test"
        scanner.pandascore_base = "https://api.pandascore.co"
        scanner.headers = {"Authorization": "Bearer test"}
        scanner.errors = {}
        opponents = [
            {"opponent": {"id": 7, "name": "Alpha"}},
            {"opponent": {"id": 8, "name": "Beta"}},
        ]
        response = Mock(status_code=200)

        response.json.return_value = {
            "id": 55,
            "status": "canceled",
            "forfeit": False,
            "winner": None,
            "opponents": opponents,
        }
        with patch("scanners.esports_scanner.requests.get", return_value=response):
            self.assertEqual(
                scanner.get_match_result(55),
                {
                    "void": True,
                    "status": "canceled",
                    "termination": "cancelled",
                    "team1_id": 7,
                    "team2_id": 8,
                },
            )

        response.json.return_value = {
            "id": 55,
            "status": "canceled",
            "forfeit": True,
            "winner": {"id": 7},
            "opponents": opponents,
        }
        with patch("scanners.esports_scanner.requests.get", return_value=response):
            self.assertEqual(
                scanner.get_match_result(55),
                {
                    "void": True,
                    "status": "canceled",
                    "termination": "forfeit",
                    "winner_team_id": 7,
                    "team1_id": 7,
                    "team2_id": 8,
                },
            )

        invalid_payloads = (
            {
                "id": 55,
                "status": "finished",
                "forfeit": False,
                "winner": {"id": 999},
                "opponents": opponents,
                "results": [
                    {"team_id": 7, "score": 2},
                    {"team_id": 8, "score": 1},
                ],
            },
            {
                "id": 55,
                "status": "finished",
                "forfeit": False,
                "winner": {"id": 7},
                "opponents": opponents,
                "results": [{"team_id": 7, "score": 2}],
            },
            {
                "id": 55,
                "status": "finished",
                "forfeit": False,
                "winner": {"id": 8},
                "opponents": opponents,
                "results": [
                    {"team_id": 7, "score": 2},
                    {"team_id": 8, "score": 1},
                ],
            },
        )
        for payload in invalid_payloads:
            response.json.return_value = payload
            with patch("scanners.esports_scanner.requests.get", return_value=response):
                self.assertIsNone(scanner.get_match_result(55))
        for provider_id in (None, 56):
            response.json.return_value = {
                "id": provider_id,
                "status": "finished",
                "forfeit": False,
                "winner": {"id": 7},
                "opponents": opponents,
                "results": [
                    {"team_id": 7, "score": 2},
                    {"team_id": 8, "score": 0},
                ],
            }
            with patch("scanners.esports_scanner.requests.get", return_value=response):
                self.assertIsNone(scanner.get_match_result(55))

    def test_esports_upcoming_range_filters_before_model_history_calls(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner.api_key = "test"
        scanner.pandascore_base = "https://api.pandascore.co"
        scanner.headers = {"Authorization": "Bearer test"}
        scanner.errors = {}
        scanner._stats_cache = {}
        scanner._format_match = Mock(
            side_effect=lambda match, game, status="live": {
                "id": match["id"],
                "status": status,
            }
        )
        response = Mock(status_code=200)
        response.json.return_value = [
            {"id": 1, "begin_at": "2030-01-02T12:00:00Z"},
            {"id": 2, "begin_at": "2030-02-02T12:00:00Z"},
        ]

        with patch(
            "scanners.esports_scanner.requests.get",
            return_value=response,
        ) as get:
            matches = scanner.get_upcoming_matches(
                "cs2",
                date(2030, 1, 1),
                date(2030, 1, 8),
            )

        self.assertEqual(matches, [{"id": 1, "status": "upcoming"}])
        self.assertEqual(scanner._format_match.call_count, 1)
        self.assertEqual(
            get.call_args.kwargs["params"]["per_page"],
            scanner.MAX_RANGE_MATCHES_PER_GAME,
        )

    def test_esports_range_enriches_only_bounded_nearest_matches(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner.api_key = "test"
        scanner.pandascore_base = "https://api.pandascore.co"
        scanner.headers = {"Authorization": "Bearer test"}
        scanner.errors = {}
        scanner._stats_cache = {}
        scanner._format_match = Mock(
            side_effect=lambda match, game, status="live", **kwargs: {
                "id": match["id"],
                "enriched": kwargs.get("enrich_history", True),
            }
        )
        response = Mock(status_code=200)
        response.json.return_value = [
            {"id": index, "begin_at": f"2030-01-0{index}T12:00:00Z"}
            for index in range(1, 6)
        ]

        with patch(
            "scanners.esports_scanner.requests.get",
            return_value=response,
        ):
            matches = scanner.get_upcoming_matches(
                "cs2",
                date(2030, 1, 1),
                date(2030, 1, 8),
            )

        self.assertEqual(len(matches), 5)
        self.assertEqual(
            sum(1 for match in matches if match["enriched"]),
            scanner.MAX_ENRICHED_RANGE_MATCHES_PER_GAME,
        )

    def test_esports_range_paginates_when_first_page_is_full(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner.api_key = "test"
        scanner.pandascore_base = "https://api.pandascore.co"
        scanner.headers = {"Authorization": "Bearer test"}
        scanner.errors = {}
        scanner._stats_cache = {}
        scanner._format_match = Mock(
            side_effect=lambda match, game, status="live", **kwargs: {
                "id": match["id"],
            }
        )
        first_page = Mock(status_code=200)
        first_page.json.return_value = [
            {"id": index, "begin_at": "2030-01-02T12:00:00Z"}
            for index in range(100)
        ]
        second_page = Mock(status_code=200)
        second_page.json.return_value = [
            {"id": 100, "begin_at": "2030-01-03T12:00:00Z"}
        ]

        with patch(
            "scanners.esports_scanner.requests.get",
            side_effect=[first_page, second_page],
        ) as get:
            matches = scanner.get_upcoming_matches(
                "cs2",
                date(2030, 1, 1),
                date(2030, 1, 8),
            )

        self.assertEqual(len(matches), 101)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(
            [call.kwargs["params"]["page"] for call in get.call_args_list],
            [1, 2],
        )

    def test_esports_combined_scan_covers_live_and_upcoming(self):
        scanner = EsportsScanner.__new__(EsportsScanner)
        scanner.api_key = "test"
        scanner.pandascore_base = "https://api.pandascore.co"
        scanner.headers = {"Authorization": "Bearer test"}
        scanner.errors = {}
        scanner._stats_cache = {}
        scanner._format_match = Mock(
            side_effect=lambda match, game, status="live": {
                "id": match["id"],
                "status": status,
            }
        )
        response = Mock(status_code=200)
        response.json.return_value = [{"id": 1}]

        with patch("scanners.esports_scanner.requests.get", return_value=response) as get:
            matches = scanner.get_matches("cs2")

        self.assertEqual(get.call_count, 2)
        urls = [call.args[0] for call in get.call_args_list]
        self.assertTrue(any(url.endswith("/matches/running") for url in urls))
        self.assertTrue(any(url.endswith("/matches/upcoming") for url in urls))
        self.assertEqual({match["status"] for match in matches}, {"live", "upcoming"})

    def test_best_bet_ranker_rejects_uncalibrated_inputs(self):
        result = BestBetFinder().find_best_bet(
            {
                "market_probabilities": [{
                    "market": "BTTS",
                    "selection": "YES",
                    "probability": 80,
                    "source": "test",
                    "calibrated": False,
                }]
            },
            minute=20,
            stats={},
        )

        self.assertEqual(result["status"], "NO_CALIBRATED_SIGNALS")
        self.assertEqual(result["all_bets"], [])

    def test_best_bet_ranker_does_not_trust_calibrated_flag_alone(self):
        result = BestBetFinder().find_best_bet(
            {
                "market_probabilities": [{
                    "market": "BTTS",
                    "selection": "YES",
                    "probability": 80,
                    "source": "test",
                    "calibrated": True,
                }]
            },
            minute=20,
            stats={},
        )

        self.assertEqual(result["status"], "NO_CALIBRATED_SIGNALS")

    def test_best_bet_ranker_accepts_complete_calibration_contract(self):
        kickoff = datetime.now(timezone.utc) + timedelta(hours=2)
        result = BestBetFinder().find_best_bet(
            {
                "market_probabilities": [{
                    "market": "BTTS",
                    "selection": "YES",
                    "probability": 70,
                    "source": "walk-forward-model",
                    "calibrated": True,
                    "league_id": 39,
                    "fixture_kickoff": kickoff.isoformat(),
                    "validation": {
                        "calibrated": True,
                        "out_of_sample": True,
                        "sample_size": 300,
                        "calibration_bins": 4,
                        "min_bin_size": 30,
                        "expected_calibration_error": 0.04,
                        "max_calibration_error": 0.08,
                        "calibration_coverage": 0.90,
                        "model_version": "test-v1",
                        "validation_end": (kickoff - timedelta(days=1)).isoformat(),
                        "league_ids": [39],
                    },
                }]
            },
            minute=20,
            stats={},
        )

        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["best_signal"]["model_price"], 1.43)


class V3EngineTests(unittest.TestCase):
    @staticmethod
    def _initialize_logistic_only(ensemble):
        ensemble.models = {
            "logistic": LogisticRegression(max_iter=1000, random_state=42),
        }

    def test_backtest_roi_requires_verified_historical_quote_provenance(self):
        engine = BacktestingEngine()
        prediction_time = datetime(2026, 1, 2, 10, 0, tzinfo=timezone.utc)
        engine.add_prediction(
            {
                "btts": {
                    "prediction": "YES",
                    "probability": 0.70,
                    "market_odds": 2.0,
                }
            },
            {"btts": "YES"},
            fixture_id=1,
            league_id=39,
            predicted_at=prediction_time,
            fixture_kickoff=prediction_time + timedelta(hours=2),
            model_trained_until=prediction_time - timedelta(days=1),
            model_version="test-v1",
        )

        metrics = engine.calculate_accuracy("btts")

        self.assertIsNone(metrics["roi"])
        self.assertEqual(metrics["total_staked"], 0)

    def test_model_selection_requires_untouched_final_holdout(self):
        rng = np.random.default_rng(42)
        features = rng.normal(size=(300, len(MatchFeatures.feature_names())))
        labels = (features[:, 0] + 0.2 * features[:, 1] > 0).astype(int)

        with patch.object(
            MLEnsemble,
            "_initialize_models",
            self._initialize_logistic_only,
        ):
            ensemble = MLEnsemble(target="btts")
            scores = ensemble.train(features, labels, target="btts")

        self.assertTrue(ensemble.is_trained)
        self.assertTrue(scores["logistic"]["holdout_passed"])
        self.assertEqual(scores["logistic"]["selection_sample_size"], 240)
        self.assertEqual(scores["logistic"]["holdout_sample_size"], 60)

    def test_regime_reversal_fails_untouched_final_holdout(self):
        rng = np.random.default_rng(7)
        features = rng.normal(size=(300, len(MatchFeatures.feature_names())))
        labels = (features[:, 0] > 0).astype(int)
        labels[-60:] = 1 - labels[-60:]

        with patch.object(
            MLEnsemble,
            "_initialize_models",
            self._initialize_logistic_only,
        ):
            ensemble = MLEnsemble(target="btts")
            scores = ensemble.train(features, labels, target="btts")

        self.assertFalse(ensemble.is_trained)
        self.assertFalse(scores["logistic"]["holdout_passed"])

    def test_active_feature_schema_has_only_ten_reproducible_values(self):
        features = MatchFeatures(
            home_attack_strength=1,
            home_defense_strength=2,
            away_attack_strength=3,
            away_defense_strength=4,
            home_form_goals_scored=5,
            home_form_goals_conceded=6,
            away_form_goals_scored=7,
            away_form_goals_conceded=8,
            home_form_points=9,
            away_form_points=10,
            home_xg_for=99,
        )

        self.assertEqual(len(features.to_array()), 10)
        self.assertEqual(len(MatchFeatures.feature_names()), 10)
        self.assertNotIn(99, features.to_array())

    def test_no_string_truthiness_in_backtest_result(self):
        backtest = BacktestingEngine()
        prediction_time = datetime.now(timezone.utc) - timedelta(days=1)
        backtest.add_prediction(
            {"btts": {"prediction": "NO", "no": 70}},
            {"btts": "NO"},
            fixture_id=1,
            league_id=39,
            predicted_at=prediction_time,
            fixture_kickoff=prediction_time + timedelta(hours=2),
            model_trained_until=prediction_time - timedelta(days=1),
            model_version="test-v1",
        )

        metrics = backtest.calculate_accuracy("btts")
        self.assertEqual(metrics["accuracy"], 1.0)
        self.assertIsNone(metrics["roi"])

    def test_backtest_rejects_prediction_before_training_cutoff(self):
        backtest = BacktestingEngine()
        prediction_time = datetime.now(timezone.utc) - timedelta(days=1)

        with self.assertRaises(ValueError):
            backtest.add_prediction(
                {"btts": {"prediction": "YES", "yes": 70}},
                {"btts": "YES"},
                fixture_id=1,
                league_id=39,
                predicted_at=prediction_time,
                fixture_kickoff=prediction_time + timedelta(hours=2),
                model_trained_until=prediction_time + timedelta(minutes=1),
                model_version="test-v1",
            )

    def test_feature_engineer_waits_for_five_prior_matches(self):
        rows = []
        for index in range(12):
            rows.append({
                "fixture_id": index + 1,
                "date": f"2026-01-{index + 1:02d}",
                "league_id": 39,
                "home_team_id": 1,
                "away_team_id": 2,
                "home_goals": index % 3,
                "away_goals": (index + 1) % 2,
                "result_code": 0,
                "btts": 0,
                "over_25": 0,
                "total_goals": 1,
            })

        features = FeatureEngineer(pd.DataFrame(rows)).calculate_features()
        self.assertEqual(len(features), 7)
        self.assertEqual(features.iloc[0]["fixture_id"], 6)

    def test_historical_collector_skips_missing_final_score(self):
        collector = HistoricalDataCollector("test")
        frame = collector._parse_fixtures([
            {
                "fixture": {"id": 1, "date": "2026-01-01T12:00:00+00:00"},
                "league": {"id": 39},
                "teams": {
                    "home": {"id": 1, "name": "Home"},
                    "away": {"id": 2, "name": "Away"},
                },
                "goals": {"home": None, "away": 0},
                "score": {},
            },
            {
                "fixture": {"id": 2, "date": "2026-01-02T12:00:00+00:00"},
                "league": {"id": 39},
                "teams": {
                    "home": {"id": 1, "name": "Home"},
                    "away": {"id": 2, "name": "Away"},
                },
                "goals": {"home": 0, "away": 0},
                "score": {},
            },
        ], 39)

        self.assertEqual(frame["fixture_id"].tolist(), [2])

    def test_calibration_requires_dense_bin_coverage(self):
        engine = BacktestingEngine()
        counts = [23 if index in {0, 4, 8} else 19 for index in range(10)]
        for bin_index, count in enumerate(counts):
            probability = (bin_index + 0.5) / 10.0
            successes = round(probability * count)
            for observation in range(count):
                engine.predictions.append({
                    "btts": {
                        "prediction": "YES",
                        "probability": probability,
                    },
                })
                engine.results.append({
                    "btts": "YES" if observation < successes else "NO",
                })

        curve = engine.calibration_curve("btts", bins=10)

        self.assertEqual(curve["evaluated_predictions"], 202)
        self.assertEqual(curve["calibrated_predictions"], 69)
        self.assertLess(curve["calibration_coverage"], 0.80)
        self.assertFalse(curve["minimum_sample_met"])

    def test_historical_collector_exposes_http_200_provider_error(self):
        collector = HistoricalDataCollector("test")
        response = Mock(status_code=200)
        response.json.return_value = {
            "errors": {"access": "account suspended"},
            "response": [],
        }

        with patch("train_ml_models.requests.get", return_value=response):
            frame = collector.collect_season_data(39, 2025)

        self.assertTrue(frame.empty)
        self.assertIn("suspended", collector.last_error)


if __name__ == "__main__":
    unittest.main()
