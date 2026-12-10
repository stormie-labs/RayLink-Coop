"""Regression checks for scheduler shadow cost-prediction accuracy reporting."""

from native_slice import ROOT, definition


def test_scheduler_shadow_report_includes_mape_for_predictions_and_empty_baseline():
    source = ROOT / "engine/src/xrEngine/xrSheduler.cpp"
    device_source = ROOT / "engine/src/xrEngine/device.cpp"
    stats = definition(source, "struct SchedulerCostStats")
    scheduler = source.read_text(encoding="utf-8-sig")
    device = device_source.read_text(encoding="utf-8-sig")

    assert "double absolute_percentage_error = 0.0;" in stats
    assert "absolute_percentage_error += 100.0 * double(error) / double(sample);" in stats
    assert "u32 percentage_samples = 0;" in stats
    assert "if (sample)" in stats
    assert "++percentage_samples;" in stats
    assert "absolute_percentage_error / double(percentage_samples)" in stats
    assert "MAPE %.1f%%" in stats
    assert "MAPE n/a" in stats
    assert "const bool predict_cost = SchedulerLog != FALSE;" in scheduler
    assert "if (predict_cost)" in scheduler
    assert "ItemsActuallyProcessed[%u] dueSelected[%u] deferred[%u] duePendingAfter[%u] budgetMs[%.3f] stepMs[%.3f]" in scheduler
    assert "const u32 processed_count = static_cast<u32>(ItemsProcessed.size());" in scheduler
    assert "const double budget_ms = double(cycles_limit - cycles_start)" in scheduler
    assert "const bool scheduler_timed = SchedulerLog != FALSE;" in device
    assert 'Msg("Scheduler: secondaryWaitMs[%.3f]"' in device
    assert "BOOL SchedulerHeavyBackoff = FALSE;" in scheduler
    assert "const bool heavy_backoff = SchedulerHeavyBackoff != FALSE;" in scheduler
    assert "dwUpdate = scheduler_backoff::adjust_interval(" in scheduler
    assert 'CMD4(CCC_Integer, "scheduler_heavy_backoff", &SchedulerHeavyBackoff, 0, 1);' in (
        ROOT / "engine/src/xrGame/console_commands.cpp"
    ).read_text(encoding="utf-8-sig")
