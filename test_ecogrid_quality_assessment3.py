"""Tests for the Assessment 3 EcoGrid quality prototype."""

import asyncio

import pytest

from ecogrid_quality_assessment3 import (
    CircuitState,
    DefectRecord,
    DefectSeverity,
    EcoGridMarketplace,
    QualityConfiguration,
    QualityDashboard,
)


def run_async(coroutine):
    return asyncio.run(coroutine)


def test_successful_trade_reduces_inventory_and_passes_fitness():
    marketplace = EcoGridMarketplace()

    result = run_async(
        marketplace.match_trade("standard trade", amount_kwh=45.0, price_per_kwh=0.15)
    )

    assert result.success is True
    assert result.fitness_passed is True
    assert result.inventory_after_trade == pytest.approx(955.0)
    assert marketplace.circuit_breaker.state == CircuitState.CLOSED


def test_insufficient_funds_create_controlled_defect_and_rollback():
    marketplace = EcoGridMarketplace()

    result = run_async(
        marketplace.match_trade(
            "insufficient funds",
            amount_kwh=900.0,
            price_per_kwh=0.50,
        )
    )

    assert result.success is False
    assert result.inventory_after_trade == pytest.approx(1000.0)
    assert result.defect is not None
    assert result.defect.defect_id == "DF-BUS-001"


def test_invalid_trade_is_rejected_before_inventory_changes():
    marketplace = EcoGridMarketplace()

    result = run_async(
        marketplace.match_trade("invalid request", amount_kwh=-5.0, price_per_kwh=0.20)
    )

    assert result.success is False
    assert result.inventory_after_trade == pytest.approx(1000.0)
    assert result.defect is not None
    assert result.defect.defect_id == "DF-VAL-001"


def test_timeout_opens_circuit_and_next_request_is_blocked():
    config = QualityConfiguration(circuit_failure_threshold=1)
    marketplace = EcoGridMarketplace(configuration=config)

    timeout_result = run_async(
        marketplace.match_trade(
            "timeout",
            amount_kwh=10.0,
            price_per_kwh=0.15,
            simulate_timeout=True,
        )
    )
    blocked_result = run_async(
        marketplace.match_trade("blocked", amount_kwh=10.0, price_per_kwh=0.15)
    )

    assert timeout_result.success is False
    assert timeout_result.fitness_passed is False
    assert marketplace.circuit_breaker.state == CircuitState.OPEN
    assert blocked_result.success is False
    assert blocked_result.defect is not None
    assert blocked_result.defect.defect_id == "DF-RES-001"


def test_quality_gate_passes_when_metrics_are_inside_thresholds():
    dashboard = QualityDashboard(
        reliability_bugs=0,
        maintainability_code_smells=2,
        security_vulnerabilities=0,
        security_review_hotspots=1,
        coverage_percent=85.0,
        duplicated_lines_percent=1.2,
    )

    assert dashboard.quality_gate_passed() is True


def test_quality_gate_fails_for_security_vulnerability():
    dashboard = QualityDashboard(
        security_vulnerabilities=1,
        coverage_percent=90.0,
    )

    assert dashboard.quality_gate_passed() is False


def test_defect_lifecycle_requires_triage_before_resolution():
    defect = DefectRecord("DF-TEST-001", "Test defect", DefectSeverity.LOW)

    with pytest.raises(ValueError):
        defect.resolve("Attempted fix")

    defect.triage("Root cause identified")
    defect.resolve("Corrective action implemented")
    defect.verify_and_close()

    assert defect.status.value == "CLOSED"
