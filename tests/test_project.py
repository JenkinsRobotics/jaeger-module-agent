"""A robot project starts the desktop app with its own packs, avatar and name, once."""
import json

from jaeger_agent.ui import project


def robot(tmp_path, avatar):
    (tmp_path / "avatars/mochi").mkdir(parents=True, exist_ok=True)
    (tmp_path / "avatars/mochi/avatar.yaml").write_text("default_representation: face\n")
    (tmp_path / "avatar.toml").write_text(f'[config.player]\navatar = "{avatar}"\n')
    return tmp_path


def test_a_new_state_folder_takes_the_projects_packs_avatar_and_name(tmp_path):
    first = project.first_settings(robot(tmp_path, "mochi"), "Mochi")
    assert (first.robot_name, first.avatar.pack, first.avatar.representation) == ("Mochi", "mochi", "face")
    assert first.avatar.library_dir == str((tmp_path / "avatars").resolve())
    assert project.first_settings(robot(tmp_path, "mochi/wave")).avatar.representation == "wave"


def test_a_project_that_names_no_avatar_keeps_the_agents_default(tmp_path):
    assert project.first_settings(robot(tmp_path, "")).avatar.pack == "jaeger"


def test_settings_a_person_already_has_are_left_alone(tmp_path):
    state = tmp_path / "state"
    project.seed(state, robot(tmp_path, "mochi"), "Mochi")
    saved = json.loads((state / "operator.json").read_text())
    saved["robot_name"] = "Renamed"
    (state / "operator.json").write_text(json.dumps(saved))
    project.seed(state, tmp_path, "Mochi")
    assert json.loads((state / "operator.json").read_text())["robot_name"] == "Renamed"
