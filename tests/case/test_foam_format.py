from simulation.case.foam_format import foam_file, format_entries, format_value


def test_values():
    assert format_value(True) == "on"
    assert format_value(0.1) == "0.1"
    assert format_value((1, 2.5, "x")) == "(1 2.5 x)"


def test_nested_dict_and_list():
    text = format_entries({"a": {"b": 1}, "c": [{"d": "e"}, (1, 2)]})
    assert "a\n{\n    b 1;\n}" in text
    assert "c\n(\n    {\n        d e;\n    }\n    (1 2)\n);" in text


def test_foam_file_header(tmp_path):
    path = tmp_path / "system/controlDict"
    foam_file(path, "dictionary", {"endTime": 10})
    text = path.read_text()
    assert "class dictionary;" in text
    assert "object controlDict;" in text
    assert text.rstrip().endswith("endTime 10;")


def test_files_are_replaced_in_one_step(tmp_path):
    from simulation.case.foam_format import foam_file

    path = tmp_path / "system/controlDict"
    foam_file(path, "dictionary", {"endTime": 10})
    foam_file(path, "dictionary", {"endTime": 20})
    assert "endTime 20;" in path.read_text()
    assert not list(path.parent.glob(".*partial"))
