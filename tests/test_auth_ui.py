from pathlib import Path

from streamlit.testing.v1 import AppTest


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def test_login_gate_hides_reports_before_authentication(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_AUTH_REQUIRED", "1")
    monkeypatch.setenv("ARTIFACTS_DIR", str(tmp_path))
    app = AppTest.from_file(str(APP_PATH)).run()
    labels = [button.label for button in app.button]
    assert "Войти" in labels
    assert "Зарегистрироваться" in labels
    assert "Проанализировать" not in labels
    assert not app.exception

    next(field for field in app.text_input if field.label == "Новый логин").set_value("student-one")
    next(field for field in app.text_input if field.label == "Новый пароль").set_value("secure password 123")
    next(field for field in app.text_input if field.label == "Повторите пароль").set_value("secure password 123")
    next(button for button in app.button if button.label == "Зарегистрироваться").click()
    app.run()
    assert not app.exception
    assert any(button.label == "Проанализировать" for button in app.button)
