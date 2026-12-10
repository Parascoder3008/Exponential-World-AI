"""The Streamlit app renders every tab without an error, in both innings and with both priors."""
from pathlib import Path

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = str(Path(__file__).resolve().parents[1] / "app.py")


def test_app_runs_end_to_end():
    at = AppTest.from_file(APP, default_timeout=180).run()
    assert not at.exception
    win = [m for m in at.metric if m.label.endswith(" win")]
    a, b = (float(m.value.rstrip("%")) for m in win[:2])
    assert a + b == pytest.approx(100.0, abs=0.11)

    at.radio(key="prior_src").set_value("model ratings").run()
    assert not at.exception
    at.radio(key="innings").set_value(2).run()
    assert not at.exception
    assert any(m.label == "Needs" for m in at.metric)

    at.selectbox(key="league").set_value("bbl").run()
    assert not at.exception
    assert at.title[0].value == "Big Bash League win predictor"
