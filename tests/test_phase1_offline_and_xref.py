"""
Unit Tests for Phase 1 Upgrades:
- Advisory Rockwell V35 XSD validation in L5XBuilder
- Granular offline inspection (list_tags, get_udt, get_aoi, list_modules)
- Structured Text (ST) routine parsing
- Cross-reference (xref) engine & search_logic across RLL and ST
"""

import pytest
from studio5000_live_mcp.l5x_builder import L5XBuilder
from studio5000_live_mcp.server import (
    set_active_project,
    list_tags,
    get_udt,
    get_aoi,
    list_modules,
    search_logic,
    read_routine,
    validate_l5x_file,
)


SAMPLE_PROJECT_L5X = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<RSLogix5000Content SchemaRevision="1.0" SoftwareRevision="38.00" TargetName="PlantCPU" TargetType="Controller" ContainsContext="false">
  <Controller Use="Target" Name="PlantCPU" ProcessorType="5069-L310ER">
    <DataTypes>
      <DataType Name="UDT_Motor" Family="NoFamily">
        <Description><![CDATA[Standard Motor UDT]]></Description>
        <Members>
          <Member Name="ZZZZZZZZZZUDT_Motor0" DataType="SINT" Hidden="true"/>
          <Member Name="Running" DataType="BOOL" Radix="Decimal" ExternalAccess="Read/Write">
            <Description><![CDATA[Motor running feedback]]></Description>
          </Member>
          <Member Name="Speed_Hz" DataType="REAL" Radix="Float" ExternalAccess="Read/Write"/>
        </Members>
      </DataType>
      <DataType Name="Internal_String_Family" Family="StringFamily">
        <Members>
          <Member Name="LEN" DataType="DINT"/>
        </Members>
      </DataType>
    </DataTypes>
    <Modules>
      <Module Name="Local" CatalogNumber="5069-L310ER" ParentModule="Local" Inhibited="false">
        <Ports><Port Id="1" Address="0" Type="5069"/></Ports>
      </Module>
      <Module Name="Pump1_VFD" CatalogNumber="PowerFlex 525-EENET" ParentModule="Local" Inhibited="true" Description="Feed Pump 1 VFD">
        <Ports><Port Id="1" Address="10.10.10.21" Type="Ethernet"/></Ports>
      </Module>
    </Modules>
    <AddOnInstructionDefinitions>
      <AddOnInstructionDefinition Name="AOI_Valve" Revision="1.0" Vendor="Acme">
        <Description><![CDATA[Valve Control AOI]]></Description>
        <Parameters>
          <Parameter Name="Cmd_Open" DataType="BOOL" Usage="Input" Required="true" Visible="true"/>
          <Parameter Name="Sts_Open" DataType="BOOL" Usage="Output" Required="true" Visible="true"/>
        </Parameters>
        <LocalTags>
          <LocalTag Name="Internal_Tmr" DataType="TIMER" ExternalAccess="None"/>
        </LocalTags>
        <Routines>
          <Routine Name="Logic" Type="ST">
            <STContent>
              <Line Number="0"><![CDATA[IF Cmd_Open THEN]]></Line>
              <Line Number="1"><![CDATA[    Sts_Open := 1; // latch status]]></Line>
              <Line Number="2"><![CDATA[END_IF;]]></Line>
            </STContent>
          </Routine>
        </Routines>
      </AddOnInstructionDefinition>
    </AddOnInstructionDefinitions>
    <Tags>
      <Tag Name="Global_EStop_OK" TagType="Base" DataType="BOOL" ExternalAccess="Read/Write"/>
      <Tag Name="Motor_1" TagType="Base" DataType="UDT_Motor" ExternalAccess="Read/Write"/>
    </Tags>
    <Programs>
      <Program Name="MainProgram" Type="Normal" MainRoutineName="MainRoutine">
        <Tags>
          <Tag Name="Prog_Step" TagType="Base" DataType="DINT" ExternalAccess="Read/Write"/>
        </Tags>
        <Routines>
          <Routine Name="MainRoutine" Type="RLL">
            <RLLContent>
              <Rung Number="0" Type="N">
                <Comment><![CDATA[Start Motor 1]]></Comment>
                <Text><![CDATA[XIC(Global_EStop_OK)LT(Prog_Step,10)OTE(Motor_1.Running);]]></Text>
              </Rung>
            </RLLContent>
          </Routine>
          <Routine Name="CalcRoutine" Type="ST">
            <STContent>
              <Line Number="0"><![CDATA[IF Motor_1.Running THEN]]></Line>
              <Line Number="1"><![CDATA[    Motor_1.Speed_Hz := 60.0;]]></Line>
              <Line Number="2"><![CDATA[END_IF;]]></Line>
            </STContent>
          </Routine>
        </Routines>
      </Program>
    </Programs>
  </Controller>
</RSLogix5000Content>
"""


@pytest.fixture
def sample_l5x_file(tmp_path):
    p = tmp_path / "plant.L5X"
    p.write_text(SAMPLE_PROJECT_L5X, encoding="utf-8")
    set_active_project(str(p))
    return str(p)


def test_list_tags_filters(sample_l5x_file):
    all_tags = list_tags()
    assert all_tags["status"] == "success"
    assert all_tags["tag_count"] == 3

    ctrl_tags = list_tags(scope="controller")
    assert ctrl_tags["tag_count"] == 2

    prog_tags = list_tags(scope="MainProgram", data_type="DINT")
    assert prog_tags["tag_count"] == 1
    assert prog_tags["tags"][0]["name"] == "Prog_Step"


def test_get_udt_skips_hidden_and_string_family(sample_l5x_file):
    res = get_udt()
    assert res["udt_count"] == 1
    udt = res["udts"][0]
    assert udt["name"] == "UDT_Motor"
    assert udt["description"] == "Standard Motor UDT"
    member_names = [m["name"] for m in udt["members"]]
    assert "Running" in member_names
    assert "Speed_Hz" in member_names
    assert "ZZZZZZZZZZUDT_Motor0" not in member_names


def test_get_aoi_includes_st_routine(sample_l5x_file):
    listing = get_aoi()
    assert listing["aoi_count"] == 1
    assert listing["aois"][0]["name"] == "AOI_Valve"

    detail = get_aoi(aoi_name="AOI_Valve")
    aoi = detail["aois"][0]
    assert aoi["parameter_count"] == 2
    assert aoi["local_tag_count"] == 1
    assert aoi["routines"][0]["type"] == "ST"
    assert "IF Cmd_Open THEN" in aoi["routines"][0]["code"]


def test_list_modules_extracts_port_slot_and_inhibited(sample_l5x_file):
    res = list_modules()
    assert res["module_count"] == 2
    vfd = next(m for m in res["modules"] if m["name"] == "Pump1_VFD")
    assert vfd["slot"] == "10.10.10.21"
    assert vfd["inhibited"] is True
    assert vfd["description"] == "Feed Pump 1 VFD"


def test_read_st_routine(sample_l5x_file):
    res = read_routine("MainProgram", "CalcRoutine")
    assert res["type"] == "ST"
    assert res["line_count"] == 3
    assert "Motor_1.Speed_Hz := 60.0;" in res["code"]


def test_search_logic_rll_and_st_and_aoi(sample_l5x_file):
    # Should find Motor_1 across both RLL (MainRoutine) and ST (CalcRoutine)
    res = search_logic("Motor_1")
    assert res["status"] == "success"
    syms = {m["symbol"] for m in res["matches"]}
    assert "Motor_1" in syms
    assert "Motor_1.Running" in syms
    assert "Motor_1.Speed_Hz" in syms

    # Instructions and ST keywords must NOT be indexed as symbols
    assert search_logic("^XIC$")["matching_symbols"] == 0
    assert search_logic("^LT$")["matching_symbols"] == 0
    assert search_logic("^IF$")["matching_symbols"] == 0

    # Should also index ST routine inside AOI_Valve
    aoi_res = search_logic("Cmd_Open")
    assert aoi_res["matching_symbols"] == 1
    assert aoi_res["matches"][0]["references"][0]["scope_type"] == "AOI"

    # Invalid regex should fall back safely to literal search without crashing
    bad_regex = search_logic("[unclosed")
    assert bad_regex["status"] == "success"
    assert bad_regex["matching_symbols"] == 0


def test_advisory_xsd_validation(tmp_path):
    xml = L5XBuilder.build_aoi_envelope(
        controller_name="TestCPU",
        aoi_name="AOI_XSD_TEST",
        rungs=["XIC(In)OTE(Out);"],
    )
    p = tmp_path / "xsd_test.L5X"
    p.write_text(xml, encoding="utf-8")

    res = validate_l5x_file(str(p), check_xsd=True)
    assert res["valid"] is True
    assert "xsd" in res
    assert res["xsd"]["xsd_checked"] is True
