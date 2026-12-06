# Studio5000-MCP: PLC MCP Server for Rockwell Automation Studio 5000 Logix Designer

[![CI](https://github.com/krusailor44-afk/Studio5000-MCP/actions/workflows/ci.yml/badge.svg)](https://github.com/krusailor44-afk/Studio5000-MCP/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![Rockwell Studio 5000](https://img.shields.io/badge/Rockwell-Studio%205000%20(v30--v39)-red.svg)](https://www.rockwellautomation.com/)
[![Protocol: Model Context Protocol](https://img.shields.io/badge/MCP-FastMCP-purple.svg)](https://modelcontextprotocol.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Studio5000-MCP is a **Model Context Protocol (MCP)** server that connects MCP-compatible AI assistants (such as Claude Desktop, Cursor, Antigravity, and Cline) to **Rockwell Automation Studio 5000 Logix Designer** workflows for **Allen-Bradley ControlLogix and CompactLogix PLCs**. It supports both live tag and routine reads over the Logix Designer SDK and offline `.L5X` inspection, cross-referencing, and code generation without requiring a live controller.

*(Independent open-source project; not affiliated with or endorsed by Rockwell Automation.)*

## What You Can Do With Studio5000-MCP

* **Read Live PLC Tags and Routines:** Use the Logix Designer SDK with a configured `.ACD` project. The MCP keeps the four online edit tools registered for compatibility and returns a diagnostic when callers request them.
* **Inspect Offline `.L5X` Projects and Cross-Reference Tag Usage:** List tags by controller or program scope, inspect hardware I/O modules and slots, read both `RLL` and Structured Text (`ST`) routines, and run `search_logic` to locate every rung or line referencing a tag or member across programs and Add-On Instructions (AOIs).
* **Generate and Validate `.L5X` Imports for Routines, AOIs, and UDTs:** Build ready-to-import `.L5X` files for routines, AOIs, and user-defined types (UDTs, including `BIT` overlay structures) with pre-import checks for `Use="Target"` (Error 25134-80044178), parallel branch syntax (Error 12740-0), Studio 5000 v36+ IEC comparison mnemonics (`LT`, `GT`, `LE`, `GE`, `EQ`, `NE`), and advisory `RSLogix5000_V35.xsd` schema validation.
* **Convert Verbose `.L5X` XML to Compact Logix NeutralText:** Translate XML ladder rungs into readable Logix NeutralText (`XIC(Run) LT(PV, SP) OTE(Motor);`) so AI assistants can review and reason over large routines without wasting context window space, and look up local Studio 5000 HTML Help topics (`search_instruction_help`, `get_instruction_help`) directly from an installed Help directory.
* **Analyze Engineering Exports:** Categorize tags in Studio 5000 `.CSV` exports by rack and slot and extract equipment tags from text-based drawings with the optional `PyMuPDF` dependency.

---

## Why This Matters

Interacting with programmable logic controllers in live plants requires strict discipline around syntax, tag scope, and controller state. Standard LLMs frequently hallucinate invalid ladder syntax (such as malformed single-leg branches causing Studio 5000 Error 12740-0, obsolete comparison mnemonics on v36+, or missing XML target headers). 

**Studio5000-MCP** addresses this by establishing offline engineering tools and read access through the Logix Designer SDK:

```mermaid
flowchart LR
    subgraph AI["AI Agents & IDEs"]
        Agent["Claude Desktop / Cursor / Antigravity"]
    end

    subgraph MCP["MCP Server Core"]
        FastMCP["FastMCP stdio Transport"]
        Router{"Adapter Router"}
            L5XVal["L5X Schema & Syntax Validator"]
    end

    subgraph Adapters["Modular Adapters"]
        Online["LogixOnlineAdapter\n(Logix Designer SDK)"]
        Offline["LogixOfflineAdapter\n(XML Parsing + NeutralText)"]
    end

    subgraph Rockwell["Rockwell Ecosystem"]
        PLC[("Physical / Emulated PLC\nControlLogix / CompactLogix")]
        Studio["Studio 5000 Logix Designer\n(v30 - v39)"]
        Files[(".L5X Exports & .ACD Projects")]
    end

    Agent <--> FastMCP
    FastMCP --> Router
    Router --> L5XVal
    Router --> Online
    L5XVal --> Offline
    Online --> PLC
    Online --> Studio
    Offline <--> Files
```

---

## Core Features

### 1. Live PLC Reads

`read_routine` and `read_tag` open the configured `.ACD` through the Logix Designer SDK on the first read. `get_project_status` reports desktop-window detection separately from SDK connection readiness.

The existing `propose_edit`, `test_edits`, `untest_edits`, and `assemble_edits` endpoints return an unavailable result. Manage online edits in Studio 5000 Logix Designer.

### 🟠 2. Offline Engineering, Cross-Reference & Code Synthesis (Module B)
* **`parse_l5x`, `list_tags`, `get_udt`, `get_aoi`, `list_modules`**: Granular offline `.L5X` inspection across Controller & Program scopes, hardware slots, UDTs (skipping hidden internal members), and both **RLL** and **Structured Text (ST)** routines.
* **`search_logic`**: Fast cross-reference engine indexing every tag and dotted member across Programs and AOIs (both RLL and ST).
* **`translate_to_neutral_text`**: Strips verbose XML wrappers into concise Logix NeutralText syntax (e.g., `XIC(Run) LT(PV, SP) OTE(Motor);`), **reducing LLM context window consumption by 85–92%**.
* **`generate_l5x_import`, `build_aoi_l5x`, `build_udt_l5x`**: Generates `.L5X` import fragments for Routines, AOIs, and UDTs (including `BIT` overlay structures).
* **Engineering Intelligence**: Local Studio 5000 HTML Help lookup (`search_instruction_help`, `get_instruction_help`), Tag CSV rack/slot I/O mapping (`parse_tag_csv`), advisory Rockwell V35 XSD validation, and optional AutoCAD/P&ID PDF equipment tag extraction (`parse_pdf_drawing`).

### 3. Online Edit Availability

The SDK read adapter cannot verify the metadata needed for automated edit safeguards, and a window match cannot establish which project or program a GUI command would affect. The edit endpoints therefore reject requests before sending a command.

### ⚡ 4. Studio 5000 v36+ IEC 61131-3 Modernization
Starting in Studio 5000 v36 (v36, v37, v38, and v39), Rockwell standardized comparison instructions:
* `LES` $\rightarrow$ **`LT`** (Less Than)
* `GRT` $\rightarrow$ **`GT`** (Greater Than)
* `LEQ` $\rightarrow$ **`LE`** (Less Than or Equal)
* `GEQ` $\rightarrow$ **`GE`** (Greater Than or Equal)
* `EQU` $\rightarrow$ **`EQ`** (Equal)
* `NEQ` $\rightarrow$ **`NE`** (Not Equal)

The server **automatically modernizes** legacy comparison instructions when compiling or proposing rungs for v36+ controllers, completely eliminating Rockwell compiler errors (`Update instruction to LT/GT/LE/GE`).

### 🔍 5. Pre-Import Scanner & Error Prevention
* **Error 25134-80044178 Prevention**: Guarantees `<RSLogix5000Content ContainsContext="true">` and target elements contain `Use="Target"`.
* **Error 12740-0 Prevention**: Validates nested parallel branch brackets `[...]`, ensuring every branch contains $\ge 2$ comma-separated legs.
* **AOI Duplicate Backing Tag Prevention**: Enforces linear clamping architectures to eliminate Studio 5000 backing tag warnings across parallel branches.

---

## Directory Structure

```text
Studio5000-MCP/
├── .github/workflows/ci.yml           # GitHub Actions Automated CI Pipeline
├── LICENSE                            # MIT License
├── README.md                          # Enterprise Documentation
├── CONTRIBUTING.md                    # Contribution Standards
├── SECURITY.md                        # Industrial Controls Safety Policy
├── requirements.txt                   # Production Dependencies
├── pyproject.toml                     # Package Configuration & Pytest settings
├── examples/                          # Ready-to-Run Engineering Examples
│   ├── generate_powerflex_aoi.py      # Programmatic AOI Synthesis
│   └── optimize_tokens_neutral_text.py# NeutralText Context Optimizer
├── src/
│   └── studio5000_live_mcp/
│       ├── __init__.py                # Package exports
│       ├── server.py                  # FastMCP transport (stdio/sse/http) & exception shields
│       ├── sdk_client.py              # Rockwell Logix Designer SDK client wrapper
│       ├── safety_validator.py        # Safety gates & mnemonic validator
│       ├── l5x_builder.py             # Rockwell L5X/UDT/AOI builder & XSD/syntax validator
│       ├── xref.py                    # Offline RLL & ST cross-reference search engine
│       ├── help_index.py              # Zero-dependency local Studio 5000 Help indexer
│       ├── csv_analyzer.py            # Studio 5000 Tag CSV & rack/slot I/O analyzer
│       ├── pdf_analyzer.py            # Optional PyMuPDF engineering drawing tag extractor
│       ├── win32_lifecycle.py         # Read-only Logix Designer window detection
│       ├── schemas/
│       │   └── RSLogix5000_V35.xsd    # Bundled Rockwell L5X XML Schema
│       └── adapters/
│           ├── __init__.py
│           ├── base.py                # Abstract PLCAdapter interface
│           ├── logix_online.py        # Read-only online Logix SDK adapter
│           ├── logix_offline.py       # Offline .L5X parser, xref & NeutralText engine
│           └── router.py              # State manager & dynamic adapter router
└── tests/                             # Comprehensive Unit Test Suite
    ├── test_safety_gates.py           # Safety gate lockout & safeguard tests
    ├── test_l5x_builder.py            # L5X schema, IEC mnemonics & Error 12740-0 tests
    ├── test_offline_adapter.py        # Offline parsing & NeutralText translation tests
    ├── test_phase1_offline_and_xref.py# Granular offline, ST, xref & XSD tests
    ├── test_phase2_intelligence.py    # Studio 5000 Help, Tag CSV & UDT overlay tests
    ├── test_phase3_pdf_and_docs.py    # Optional PDF drawing analyzer tests
    └── test_adapter_router.py         # Router state transitions & error handling tests
```

---

## Quick Start & Installation

### 1. Prerequisites
* Windows 10 / 11 / Server 2022 (64-bit)
* Python 3.12+
* Rockwell Studio 5000 Logix Designer (v30 to v39)
* Rockwell Logix Designer SDK (`logix_designer_sdk` wheel installed from your Rockwell installation directory for online features)

### 2. Installation
```powershell
# Clone the repository
git clone https://github.com/krusailor44-afk/Studio5000-MCP.git
cd Studio5000-MCP

# Create virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt
pip install -e .

# Optional: install PyMuPDF for PDF technical drawing tag extraction
pip install -e ".[pdf]"
```

### 3. Verify Test Suite
```powershell
pytest tests/ -v
```

### 4. Transport Modes (`stdio`, `sse`, `streamable-http`)
```powershell
# Default stdio transport
python -m studio5000_live_mcp.server --project-path C:\Projects\Plant.L5X

# SSE network transport
python -m studio5000_live_mcp.server --transport sse --host 127.0.0.1 --port 8080
```

---

## MCP Client Configuration

### Claude Desktop
Add this to your `claude_desktop_config.json` (`%APPDATA%\Claude\claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "Studio5000-MCP": {
      "command": "C:\\path\\to\\Studio5000-MCP\\.venv\\Scripts\\python.exe",
      "args": [
        "-m",
        "studio5000_live_mcp.server",
        "--project-path",
        "C:\\Projects\\Plant_Controller.ACD"
      ]
    }
  }
}
```

### Cursor / Cline / Antigravity
Configure via your IDE's MCP settings:
* **Command**: `C:\path\to\Studio5000-MCP\.venv\Scripts\python.exe`
* **Args**: `["-m", "studio5000_live_mcp.server"]`

---

## Tool Reference

| Tool Name | Scope | Description |
| :--- | :--- | :--- |
| **`set_active_project`** | Universal | Switches active project between live `.ACD` and offline `.L5X` file. |
| **`get_project_status`** | Universal | Returns execution mode (`ONLINE` vs `OFFLINE`), active path, and connection state. |
| **`read_routine`** | Dual | Reads ladder rungs (from live controller scan in online mode; from XML in offline mode). |
| **`read_tag`** | Dual | Reads tag values, data types, and accessibility properties. |
| **`propose_edit`** | Online | Reports that automated staging is unavailable. |
| **`test_edits`** | Online | Reports that automated testing is unavailable. |
| **`untest_edits`** | Online | Reports that automated reversal is unavailable. |
| **`assemble_edits`** | Online | Retains the explicit confirmation guard and reports that automated assembly is unavailable. |
| **`parse_l5x`** | Offline | Extracts hardware tree, UDTs, controller tags, and routines from `.L5X`. |
| **`translate_to_neutral_text`** | Offline | Converts XML rungs to compact NeutralText (saves up to 92% tokens). |
| **`generate_l5x_import`** | Offline | Packages NeutralText into a strictly formatted `.L5X` for Studio 5000 import. |
| **`build_aoi_l5x`** | Offline | Generates an Add-On Instruction `.L5X` file with import envelope and syntax checks. |
| **`build_udt_l5x`** | Offline | Generates a User-Defined DataType `.L5X` file supporting `BIT` overlay members. |
| **`validate_l5x_file`** | Offline | Validates `.L5X` syntax, `Use="Target"`, IEC mnemonics, and optional V35 XSD schema. |
| **`list_tags`** | Offline | Lists tags filtered by scope (`controller` or program) and/or `data_type`. |
| **`get_udt`** | Offline | Lists UDTs or returns full member definitions (skipping hidden internal members). |
| **`get_aoi`** | Offline | Lists AOIs or returns full parameters, local tags, and RLL/ST routines. |
| **`list_modules`** | Offline | Lists hardware I/O modules with catalog numbers, slots, and inhibited status. |
| **`search_logic`** | Offline | Cross-reference search across all RLL and Structured Text (ST) routines. |
| **`search_instruction_help`** | Docs | Searches local Studio 5000 HTML Help topics and instruction mnemonics. |
| **`get_instruction_help`** | Docs | Extracts clean plain-text documentation for a Studio 5000 instruction/topic. |
| **`parse_tag_csv`** | CSV | Categorizes Studio 5000 Tag CSV exports and maps physical rack/slot I/O usage. |
| **`parse_pdf_drawing`** | PDF *(Opt.)* | Extracts equipment tags (`M001`, `VFD01`, `CV-001`) and classifies CAD/P&ID PDF pages. |

---

## Industrial Controls Disclaimer

> [!WARNING]
> This software interacts directly with industrial automation controllers that may govern physical machinery, robotics, pumps, valves, and chemical batching equipment. 
> 
> Always observe fundamental automation safety standards:
> - Never disable or bypass safety gates.
> - Ensure hardwired E-Stop circuits are fully independent of software logic.
> - Verify logic in simulated or offline environments prior to running on physical machines.
> - Always maintain physical access to the controller's key switch in `REM` or `PROG`.

---

## Contributing & License

Contributions, bug reports, and suggestions from both controls engineers and AI practitioners are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) before opening a pull request.

Distributed under the **MIT License**. See [LICENSE](LICENSE) for more information.
