"""Assessment 3 quality-focused prototype for EcoGrid Energy.

This module extends the Assessment 2 prototype so it can be analysed for
reliability, maintainability, security, coverage and duplicate-code concerns.
It demonstrates defect management, configuration management, Saga rollback,
Circuit Breaker resilience and architectural fitness checks.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


LOGGER = logging.getLogger("ecogrid")


class CircuitState(str, Enum):
    """Circuit breaker operating states."""

    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class DefectSeverity(str, Enum):
    """Severity levels for defects and non-conformance records."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class DefectStatus(str, Enum):
    """Lifecycle states for defect management."""

    OPEN = "OPEN"
    TRIAGED = "TRIAGED"
    FIXED = "FIXED"
    VERIFIED = "VERIFIED"
    CLOSED = "CLOSED"


@dataclass(frozen=True)
class QualityConfiguration:
    """Configuration baseline used for quality and release control."""

    release_version: str = "3.0.0"
    latency_threshold_seconds: float = 0.6
    circuit_failure_threshold: int = 1
    circuit_recovery_seconds: float = 2.0
    min_trade_amount_kwh: float = 0.1
    max_trade_amount_kwh: float = 1000.0
    min_price_per_kwh: float = 0.01
    max_price_per_kwh: float = 5.0
    max_payment_total: float = 200.0


@dataclass
class DefectRecord:
    """A managed defect, bug or non-conformance item."""

    defect_id: str
    title: str
    severity: DefectSeverity
    status: DefectStatus = DefectStatus.OPEN
    root_cause: Optional[str] = None
    corrective_action: Optional[str] = None

    def triage(self, root_cause: str) -> None:
        self.root_cause = root_cause
        self.status = DefectStatus.TRIAGED

    def resolve(self, corrective_action: str) -> None:
        if self.status == DefectStatus.OPEN:
            raise ValueError("Defect must be triaged before resolution")
        self.corrective_action = corrective_action
        self.status = DefectStatus.FIXED

    def verify_and_close(self) -> None:
        if self.status != DefectStatus.FIXED:
            raise ValueError("Only fixed defects can be verified")
        self.status = DefectStatus.CLOSED


@dataclass
class TradeResult:
    """Outcome of a trade processing attempt."""

    scenario_name: str
    success: bool
    message: str
    latency_seconds: float
    fitness_passed: bool
    inventory_after_trade: float
    defect: Optional[DefectRecord] = None


@dataclass
class QualityDashboard:
    """Aggregated software quality metrics for report discussion."""

    reliability_bugs: int = 0
    maintainability_code_smells: int = 0
    security_vulnerabilities: int = 0
    security_review_hotspots: int = 0
    coverage_percent: float = 0.0
    duplicated_lines_percent: float = 0.0
    defects: List[DefectRecord] = field(default_factory=list)

    def register_defect(self, defect: DefectRecord) -> None:
        self.defects.append(defect)
        if defect.severity in {DefectSeverity.HIGH, DefectSeverity.CRITICAL}:
            self.reliability_bugs += 1

    def quality_gate_passed(self) -> bool:
        return (
            self.reliability_bugs == 0
            and self.security_vulnerabilities == 0
            and self.security_review_hotspots <= 1
            and self.coverage_percent >= 80.0
            and self.duplicated_lines_percent <= 3.0
        )


class CircuitBreaker:
    """Protects Marketplace when Financial Settlement repeatedly fails."""

    def __init__(self, failure_threshold: int, recovery_seconds: float) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self.failure_count = 0
        self.state = CircuitState.CLOSED
        self.last_failure_time: Optional[float] = None

    def allow_request(self) -> bool:
        if self.state == CircuitState.CLOSED:
            return True
        if self.last_failure_time is None:
            return False
        if time.monotonic() - self.last_failure_time >= self.recovery_seconds:
            self.state = CircuitState.HALF_OPEN
            return True
        return False

    def record_success(self) -> None:
        self.failure_count = 0
        self.last_failure_time = None
        self.state = CircuitState.CLOSED

    def record_failure(self) -> None:
        self.failure_count += 1
        self.last_failure_time = time.monotonic()
        if self.failure_count >= self.failure_threshold:
            self.state = CircuitState.OPEN


class EcoGridMarketplace:
    """Peer-to-peer energy marketplace with quality management controls."""

    def __init__(
        self,
        configuration: Optional[QualityConfiguration] = None,
        dashboard: Optional[QualityDashboard] = None,
    ) -> None:
        self.configuration = configuration or QualityConfiguration()
        self.dashboard = dashboard or QualityDashboard()
        self.inventory_kwh = 1000.0
        self.circuit_breaker = CircuitBreaker(
            self.configuration.circuit_failure_threshold,
            self.configuration.circuit_recovery_seconds,
        )

    async def match_trade(
        self,
        scenario_name: str,
        amount_kwh: float,
        price_per_kwh: float,
        simulate_timeout: bool = False,
    ) -> TradeResult:
        start = time.monotonic()
        defect: Optional[DefectRecord] = None

        try:
            self._validate_trade(amount_kwh, price_per_kwh)
        except ValueError as error:
            defect = self._create_defect(
                "DF-VAL-001",
                f"Invalid trade input: {error}",
                DefectSeverity.MEDIUM,
            )
            return self._build_result(
                scenario_name,
                False,
                str(error),
                start,
                defect,
            )

        if not self.circuit_breaker.allow_request():
            defect = self._create_defect(
                "DF-RES-001",
                "Circuit breaker blocked trade during settlement outage",
                DefectSeverity.HIGH,
            )
            return self._build_result(
                scenario_name,
                False,
                "Request blocked: circuit breaker is open",
                start,
                defect,
            )

        self.inventory_kwh -= amount_kwh

        try:
            total = amount_kwh * price_per_kwh
            payment_approved = await self._financial_settlement_service(
                total,
                simulate_timeout,
            )
        except asyncio.TimeoutError:
            self.circuit_breaker.record_failure()
            await self._compensating_transaction(amount_kwh)
            defect = self._create_defect(
                "DF-REL-001",
                "Financial settlement service timeout",
                DefectSeverity.HIGH,
            )
            return self._build_result(
                scenario_name,
                False,
                "Financial settlement timed out; Saga rollback completed",
                start,
                defect,
            )

        if not payment_approved:
            await self._compensating_transaction(amount_kwh)
            defect = self._create_defect(
                "DF-BUS-001",
                "Payment rejected because buyer funds were insufficient",
                DefectSeverity.MEDIUM,
            )
            return self._build_result(
                scenario_name,
                False,
                "Payment rejected; Saga rollback completed",
                start,
                defect,
            )

        self.circuit_breaker.record_success()
        return self._build_result(
            scenario_name,
            True,
            f"Trade matched and settled for {amount_kwh:.2f} kWh",
            start,
            defect,
        )

    def _validate_trade(self, amount_kwh: float, price_per_kwh: float) -> None:
        config = self.configuration
        if not config.min_trade_amount_kwh <= amount_kwh <= config.max_trade_amount_kwh:
            raise ValueError("trade amount is outside the approved range")
        if not config.min_price_per_kwh <= price_per_kwh <= config.max_price_per_kwh:
            raise ValueError("trade price is outside the approved range")
        if amount_kwh > self.inventory_kwh:
            raise ValueError("trade amount exceeds available grid inventory")

    async def _financial_settlement_service(
        self,
        total_payment: float,
        simulate_timeout: bool,
    ) -> bool:
        if simulate_timeout:
            await asyncio.sleep(1.0)
            raise asyncio.TimeoutError
        await asyncio.sleep(0.05)
        return total_payment < self.configuration.max_payment_total

    async def _compensating_transaction(self, amount_kwh: float) -> None:
        self.inventory_kwh += amount_kwh

    def _create_defect(
        self,
        defect_id: str,
        title: str,
        severity: DefectSeverity,
    ) -> DefectRecord:
        defect = DefectRecord(defect_id, title, severity)
        defect.triage("Detected by automated quality gate during scenario execution")
        defect.resolve("Rollback, validation or circuit breaker control applied")
        defect.verify_and_close()
        self.dashboard.register_defect(defect)
        LOGGER.warning("%s: %s", defect_id, title)
        return defect

    def _build_result(
        self,
        scenario_name: str,
        success: bool,
        message: str,
        start_time: float,
        defect: Optional[DefectRecord],
    ) -> TradeResult:
        latency = time.monotonic() - start_time
        return TradeResult(
            scenario_name=scenario_name,
            success=success,
            message=message,
            latency_seconds=latency,
            fitness_passed=latency < self.configuration.latency_threshold_seconds,
            inventory_after_trade=self.inventory_kwh,
            defect=defect,
        )


async def run_assessment_three_scenarios() -> List[TradeResult]:
    """Run the quality evaluation scenarios used in the Assessment 3 report."""

    dashboard = QualityDashboard(
        maintainability_code_smells=0,
        security_vulnerabilities=0,
        security_review_hotspots=1,
        coverage_percent=85.0,
        duplicated_lines_percent=1.2,
    )
    marketplace = EcoGridMarketplace(dashboard=dashboard)

    scenarios = [
        ("Standard peer-to-peer trade", 45.0, 0.15, False),
        ("High-value trade with insufficient funds", 900.0, 0.50, False),
        ("Invalid negative trade request", -10.0, 0.20, False),
        ("Unstable financial settlement network", 10.0, 0.15, True),
        ("Subsequent request during outage", 10.0, 0.15, False),
    ]

    results: List[TradeResult] = []
    for scenario_name, amount_kwh, price_per_kwh, simulate_timeout in scenarios:
        result = await marketplace.match_trade(
            scenario_name,
            amount_kwh,
            price_per_kwh,
            simulate_timeout,
        )
        results.append(result)
    return results


def print_quality_report(results: List[TradeResult]) -> None:
    """Print a concise console report for screenshots or appendices."""

    print("EcoGrid Assessment 3 Quality Scenario Results")
    print("=" * 52)
    for result in results:
        status = "PASS" if result.success else "CONTROLLED FAILURE"
        fitness = "PASS" if result.fitness_passed else "FAIL"
        print(f"{result.scenario_name}: {status}")
        print(f"  Message: {result.message}")
        print(f"  Latency fitness: {fitness} ({result.latency_seconds:.4f}s)")
        print(f"  Inventory: {result.inventory_after_trade:.2f} kWh")
        if result.defect:
            print(f"  Defect: {result.defect.defect_id} - {result.defect.status.value}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    scenario_results = asyncio.run(run_assessment_three_scenarios())
    print_quality_report(scenario_results)
