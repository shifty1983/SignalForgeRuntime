from __future__ import annotations

import inspect
import unittest

from signalforge.backtesting import (
    historical_strategy_candidate_rows_builder as legacy_builder,
)
from signalforge.backtesting import (
    historical_strategy_candidate_rows_cli as legacy_cli,
)
from signalforge.engines.strategy_selection import (
    strategy_candidate_rows as core_builder,
)
from signalforge.engines.strategy_selection import (
    strategy_candidate_rows_cli as core_cli,
)


class StrategyCandidateRowsCoreMigrationTests(
    unittest.TestCase
):
    def test_builder_function_identity(
        self,
    ) -> None:
        self.assertIs(
            legacy_builder
            .build_historical_strategy_candidate_rows,
            core_builder
            .build_historical_strategy_candidate_rows,
        )

        self.assertIs(
            legacy_builder
            .build_historical_strategy_candidate_rows_artifact,
            core_builder
            .build_historical_strategy_candidate_rows_artifact,
        )

    def test_builder_signatures_match(
        self,
    ) -> None:
        self.assertEqual(
            inspect.signature(
                legacy_builder
                .build_historical_strategy_candidate_rows
            ),
            inspect.signature(
                core_builder
                .build_historical_strategy_candidate_rows
            ),
        )

        self.assertEqual(
            inspect.signature(
                legacy_builder
                .build_historical_strategy_candidate_rows_artifact
            ),
            inspect.signature(
                core_builder
                .build_historical_strategy_candidate_rows_artifact
            ),
        )

    def test_cli_identity(
        self,
    ) -> None:
        self.assertIs(
            legacy_cli.main,
            core_cli.main,
        )

        self.assertIs(
            legacy_cli.build_parser,
            core_cli.build_parser,
        )

    def test_core_builder_is_importable(
        self,
    ) -> None:
        self.assertTrue(
            callable(
                core_builder
                .build_historical_strategy_candidate_rows
            )
        )

        self.assertTrue(
            callable(
                core_builder
                .build_historical_strategy_candidate_rows_artifact
            )
        )


if __name__ == "__main__":
    unittest.main()
