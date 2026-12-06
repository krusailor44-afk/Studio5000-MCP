import asyncio
from enum import Enum
from pathlib import Path
from types import SimpleNamespace

import pytest

from studio5000_live_mcp import sdk_client


class ConnectedState(Enum):
    OFFLINE = 0
    ONLINE = 1


class AsyncProject:
    def __init__(self, path):
        self.path = path
        self.state = ConnectedState.OFFLINE
        self.closed = False

    async def read_connected_state(self):
        return self.state

    async def go_online(self):
        self.state = ConnectedState.ONLINE

    async def partial_export_to_xml_file(self, xpath, file_path):
        output = Path(file_path)
        assert not output.exists()
        if "Routine" in xpath:
            assert xpath == "Controller/Programs/Program[@Name='Main']/Routines/Routine[@Name='Logic']"
            body = (
                "<Programs><Program Name='Main'><Routines><Routine Name='Logic' Type='RLL'>"
                "<RLLContent><Rung Number='4' Type='I'><Text>NOP();</Text></Rung></RLLContent>"
                "</Routine></Routines></Program></Programs>"
            )
        else:
            assert xpath == "Controller/Tags/Tag[@Name='AuditCounter']"
            body = "<Tags><Tag Name='AuditCounter' DataType='LINT'/></Tags>"
        output.write_text(f"<RSLogix5000Content><Controller>{body}</Controller></RSLogix5000Content>")

    async def get_tag_value_lint(self, xpath, mode):
        assert xpath == "Controller/Tags/Tag[@Name='AuditCounter']"
        assert mode is ConnectedState.ONLINE
        return 1 << 40

    def close(self):
        self.closed = True


@pytest.fixture
def sdk_project(monkeypatch, tmp_path):
    path = tmp_path / "offline.ACD"
    path.touch()
    project = AsyncProject(str(path))

    async def open_project(path):
        assert path == project.path
        return project

    monkeypatch.setattr(sdk_client, "SDK_AVAILABLE", True)
    monkeypatch.setattr(sdk_client, "ConnectedState", ConnectedState, raising=False)
    monkeypatch.setattr(sdk_client, "OperationMode", ConnectedState, raising=False)
    monkeypatch.setattr(sdk_client, "sdk", SimpleNamespace(
        LogixProject=SimpleNamespace(open_logix_project=open_project)
    ))
    return project, sdk_client.Studio5000SDKClient(str(path))


def test_sdk_reads_await_async_calls_and_keep_tag_width(sdk_project):
    project, client = sdk_project
    assert client.is_online is False
    tag = asyncio.run(client.read_tag("AuditCounter"))
    routine = asyncio.run(client.read_routine("Main", "Logic"))
    assert tag["value"] == 1 << 40
    assert routine["has_pending_edits"] is True
    assert routine["rungs"][0]["logic"] == "NOP();"
    assert client.is_online is True
    client.close()
    assert project.closed and not client.is_online


def test_sdk_closes_connection_attempt_if_controller_stays_offline(sdk_project):
    project, client = sdk_project

    async def remain_offline():
        pass

    project.go_online = remain_offline
    with pytest.raises(RuntimeError, match="still in state OFFLINE"):
        asyncio.run(client.connect())
    assert project.closed and not client.is_online
    assert client.project is None
