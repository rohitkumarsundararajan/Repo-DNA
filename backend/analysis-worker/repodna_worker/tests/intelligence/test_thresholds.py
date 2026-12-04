from repodna_worker.intelligence import thresholds as t


def _numbers(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from _numbers(v)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield value


def test_all_numbers_are_positive():
    for table in (t.SMELL_THRESHOLDS, t.SOLID_THRESHOLDS, t.CRITICAL_FILE_RULES):
        numbers = list(_numbers(table))
        assert numbers and all(n > 0 for n in numbers)


def test_expected_sections_exist():
    assert {"long_method", "god_class", "long_param_list", "deep_nesting",
            "high_complexity", "god_module", "duplicates", "feature_envy"} <= set(t.SMELL_THRESHOLDS)
    assert {"srp", "dip", "ocp"} <= set(t.SOLID_THRESHOLDS)


def test_entry_points_match():
    for path in ("app/main.py", "src/index.ts", "webpack.config.js", "bin/run", "manage.py"):
        assert t.is_entry_point(path), path


def test_normal_files_are_not_entry_points():
    for path in ("app/services/user_service.py", "src/utils/formatDate.js"):
        assert not t.is_entry_point(path), path


def test_existing_skip_rules_still_work():
    assert t.is_test_or_fixture("tests/test_x.py")
    assert t.is_test_or_fixture("app/fixtures/data.py")
    assert not t.is_test_or_fixture("app/services/user_service.py")
    assert t.is_test_file("src/__tests__/a.test.ts")