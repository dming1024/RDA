# R-Discovery Agent

## Conversational Scientific Research Agent

### Product Requirements & Technical Development Specification

**Document Version:** v1.0\
**Product:** R-Discovery Agent (RDA)\
**Document Type:** Product Requirements, Software Architecture &
Development Specification\
**Development Strategy:** M0--M6\
**Target Platform:** Ubuntu Linux\
**Primary Users:** Bioinformatics researchers, computational biologists,
and scientific research teams\
**Architecture:** Python + FastAPI + React + Vite + Docker +
R/Bioconductor\
**Interaction Paradigm:** Conversation-first, Workspace-based,
Controlled Autonomy

------------------------------------------------------------------------

# 1. Executive Summary

## 1.1 Product Vision

R-Discovery Agent (RDA) is a local-first, conversational AI agent
designed to assist researchers in conducting reproducible scientific
data analysis.

RDA is not intended to be another traditional bioinformatics web
application in which users manually upload files, select analysis
parameters from dropdown menus, complete multiple configuration forms,
and execute predefined workflows.

Instead, RDA should behave like an intelligent scientific research
assistant.

Users communicate with RDA through natural language. They describe their
research objectives, specify where their data are stored, and explain
the experimental context when necessary.

RDA is responsible for understanding the request, inspecting the data,
identifying missing scientific information, conducting interactive
scientific interviews, developing an analysis plan, requesting approval,
executing the analysis, validating results, and generating reproducible
reports.

The intended user experience should be conceptually similar to Claude
Code or OpenClaw:

-   Natural-language interaction as the primary interface.
-   Autonomous task understanding and planning.
-   Access to authorized local files and project directories.
-   Dynamic tool and skill invocation.
-   Persistent project and task context.
-   Transparent execution and progress reporting.
-   Human approval before consequential scientific execution.
-   Reproducible outputs and complete execution provenance.

The defining principle is:

**The user describes the scientific problem. RDA determines how to
investigate it, asks for missing information, and executes the approved
scientific workflow.**

## 1.2 Product Positioning

RDA should be developed as a:

**Conversational Scientific Data Analysis Agent**

It combines five capabilities:

1.  Scientific task understanding.
2.  Local scientific data discovery and inspection.
3.  Interactive experimental-design understanding.
4.  Autonomous but controlled analysis planning and execution.
5.  Scientific result interpretation and reproducible reporting.

The system must integrate AI reasoning with deterministic scientific
software.

LLMs should help interpret natural language, extract information,
formulate questions, and organize workflows. They must not independently
determine whether an experimental design is scientifically valid or
bypass execution controls.

## 1.3 Core Product Principles

  -----------------------------------------------------------------------
  Principle                           Requirement
  ----------------------------------- -----------------------------------
  Conversation-first                  Natural language is the primary
                                      interaction mechanism

  Scientific intelligence             Understand experimental design,
                                      data types, and analysis
                                      assumptions

  Controlled autonomy                 Agent can plan autonomously but
                                      must request approval at defined
                                      boundaries

  Local-first                         Scientific data remain in the
                                      user's authorized local environment
                                      by default

  Tool-driven execution               Real analysis is performed by
                                      registered tools and Skills

  Scientific validation               Scientific validity is assessed
                                      independently of successful code
                                      execution

  Reproducibility                     Parameters, software versions,
                                      inputs, logs, and outputs are
                                      recorded

  Extensibility                       New analysis capabilities can be
                                      added through a plugin-based Skill
                                      system

  Transparency                        Users can inspect what the Agent
                                      knows, assumes, requests, and
                                      executes
  -----------------------------------------------------------------------

------------------------------------------------------------------------

# 2. Product Objectives and Non-Objectives

## 2.1 Primary Objectives

RDA must enable a researcher to complete a scientific analysis through a
natural-language workflow.

The target workflow is:

1.  Describe a scientific question.
2.  Identify a local data directory or existing project.
3.  Let RDA inspect the available files.
4.  Let RDA identify data characteristics and possible analysis types.
5.  Answer scientific questions through conversation.
6.  Let RDA construct a structured experimental design.
7.  Review and approve the proposed analysis plan.
8.  Review and approve the executable analysis code or approved
    execution specification.
9.  Execute the analysis in an isolated runtime.
10. Inspect scientific results, QC outputs, and reports.

The user should not need to manually configure every technical
parameter.

## 2.2 Secondary Objectives

-   Support multiple scientific projects.
-   Maintain persistent project context.
-   Support multiple LLM providers.
-   Support local models through Ollama.
-   Support cloud-based OpenAI-compatible providers.
-   Allow researchers to create and register new Skills.
-   Provide transparent analysis provenance.
-   Support resumable tasks and recoverable execution.
-   Support both bioinformatics and general R-based statistical
    analysis.

## 2.3 Non-Objectives for the Initial Release

The following should not be included in the first production-oriented
release:

-   Multi-agent collaboration.
-   Unrestricted autonomous execution.
-   Unrestricted shell access.
-   Arbitrary Docker image selection by users.
-   Arbitrary Docker command execution.
-   Automatic scientific conclusions without validation.
-   Automatic registration of unverified Skills.
-   Automatic modification of original input files.
-   Unrestricted access to the host filesystem.
-   Autonomous publication or submission of scientific results.

RDA should initially use a single Agent with a well-defined tool and
Skill execution architecture.

------------------------------------------------------------------------

# 3. User Experience and Interaction Model

## 3.1 Conversation-first Interface

The Chat interface is the central component of RDA.

Users should be able to initiate and manage scientific tasks through
natural-language instructions.

Example:

> I want to perform differential expression analysis using my RNA-seq
> data. The data are located in `/home/user/data/GSE297974/`. Please
> inspect the files and determine whether the data are suitable for
> DESeq2 analysis.

RDA should understand the task and initiate the workflow without
requiring the user to navigate multiple configuration pages.

The Agent should respond with:

-   Task interpretation.
-   Data inspection results.
-   Missing information.
-   Scientific questions.
-   Proposed next actions.

The interaction must remain conversational throughout the task.

## 3.2 Three-Panel Workspace

The primary application interface should consist of three areas.

### A. Left Panel --- Project Workspace

Responsibilities:

-   Project creation and management.
-   Project history.
-   Local data directory configuration.
-   File browser.
-   Registered Skills.
-   Previous analysis tasks.
-   Generated reports and outputs.

Example structure:

``` text
R-Discovery Agent
│
├── Projects
│   ├── GSE297974
│   ├── Drug Resistance Study
│   └── Target Discovery
│
├── Skills
│   ├── Bulk RNA-seq
│   ├── Differential Expression
│   ├── Visualization
│   └── Enrichment Analysis
│
└── History
    ├── Task 001
    └── Task 002
```

### B. Center Panel --- Conversational Agent

This is the primary interaction area.

It must support:

-   Natural-language task initiation.
-   Follow-up questions.
-   Scientific interview.
-   Context correction.
-   Analysis plan discussion.
-   Approval requests.
-   Execution updates.
-   Error explanations.
-   Result interpretation.

The interface should not require users to complete a questionnaire
before they can communicate with the Agent.

### C. Right Panel --- Task and Execution Context

This panel provides a structured view of the current task.

Suggested sections:

-   Task status.
-   Data inspection.
-   Experimental design.
-   Scientific assumptions.
-   Analysis plan.
-   Selected Skills.
-   Execution progress.
-   Logs.
-   Results.
-   Provenance.

The right panel should update automatically when the Agent extracts new
information or changes task state.

## 3.3 Conversational Scientific Interview

This is one of the most important components of RDA.

The system must replace the current form-driven experimental-design
interview with a dynamic conversational interview engine.

The Agent should ask only questions that are necessary for the current
analysis.

Example:

**User:**

> Please compare WTKO and KQKO using my RNA-seq data.

**RDA:**

> I found a count matrix containing 12 sample columns. Before defining
> the experimental design, I need to confirm how these samples are
> assigned to the two groups.

**User:**

> The first six samples are WTKO, and the remaining six are KQKO. Each
> sample represents an independent biological replicate.

**RDA:**

> Understood. I have recorded six independent biological replicates per
> group as user-confirmed information. Should WTKO be used as the
> reference group?

**User:**

> Yes.

**RDA:**

> The proposed contrast will therefore be KQKO versus WTKO. I will now
> validate the design and check whether the selected DESeq2 workflow is
> appropriate.

### Interview Requirements

The interview engine must:

1.  Identify information already available from files.
2.  Identify information explicitly provided by the user.
3.  Identify information that remains unknown.
4.  Generate the next necessary question.
5.  Extract multiple fields from a single user response.
6.  Support corrections to previously supplied information.
7.  Revalidate dependent information after a correction.
8.  Persist all confirmed information.
9.  Avoid repeatedly asking questions that have already been answered.
10. Distinguish confirmed information from inferred information.

The interview should be adaptive rather than a fixed sequence of
questions.

------------------------------------------------------------------------

# 4. Scientific Context Management

## 4.1 Core Requirement

Natural-language conversation must be converted into structured
scientific context.

The Agent must not rely exclusively on conversational history when
determining execution parameters.

Every relevant scientific fact must be represented in a structured
context object.

## 4.2 Information Provenance Categories

Every extracted field must have an explicit evidence source.

Three primary categories are required.

**File-derived facts**

Information obtained directly from files or deterministic inspection.

Examples:

-   Number of rows and columns.
-   Sample names.
-   Gene identifiers.
-   Data type.
-   Matrix orientation.
-   Missing values.
-   Count distribution.

**User-confirmed facts**

Information explicitly provided or confirmed by the researcher.

Examples:

-   Biological replicate definitions.
-   Experimental groups.
-   Control group.
-   Treatment conditions.
-   Experimental pairing.
-   Organism, when not independently established.

**Agent-inferred hypotheses**

Information suggested by the Agent but not yet confirmed.

Examples:

-   Possible sample grouping based on column names.
-   Possible experimental design based on metadata.
-   Potential batch effects.
-   Possible gene identifier type.

Inferred information must never silently become confirmed scientific
information.

## 4.3 Context Schema

A preliminary context schema is shown below.

``` json
{
  "task_id": "task_001",
  "analysis_type": "bulk_rnaseq",
  "input": {
    "data_directory": "/home/user/data/GSE297974",
    "count_matrix": {
      "value": "counts_raw.csv",
      "status": "file_verified",
      "source": "file_inspection"
    }
  },
  "organism": {
    "value": "human",
    "status": "user_confirmed"
  },
  "experimental_design": {
    "groups": {
      "value": ["WTKO", "KQKO"],
      "status": "user_confirmed"
    },
    "reference_group": {
      "value": "WTKO",
      "status": "user_confirmed"
    },
    "biological_replicates": {
      "value": {
        "WTKO": 6,
        "KQKO": 6
      },
      "status": "user_confirmed"
    },
    "pairing": {
      "value": null,
      "status": "missing"
    }
  },
  "analysis": {
    "method": "DESeq2",
    "normalization": "median_ratio"
  }
}
```

This is an illustrative schema, not a complete production schema.

The implementation must additionally record:

-   Field identifier.
-   Evidence source.
-   Original user statement or inspection result.
-   Confidence or verification status where appropriate.
-   Timestamp.
-   Version.
-   Whether the field is required.
-   Whether a correction invalidates dependent decisions.

## 4.4 Context Update and Versioning

The context manager must support:

-   Adding new information.
-   Updating an existing field.
-   Invalidating dependent fields.
-   Recording the history of changes.
-   Rebuilding the analysis plan when necessary.

For example, changing the experimental groups after plan approval must
invalidate the previous plan approval.

The system must never continue execution using stale scientific
assumptions.

------------------------------------------------------------------------

# 5. Local Data Access and Data Discovery

## 5.1 Local-first Architecture

RDA must run on the user's Ubuntu environment and access authorized
local data directories.

Users should be able to specify a path conversationally.

Example:

> My RNA-seq data are located in `/home/user/data/GSE297974/`. Please
> inspect the directory.

The Agent should call the backend data-discovery tool.

The LLM itself must not receive unrestricted filesystem access.

## 5.2 Authorized Directory Management

The backend must maintain an explicit allowlist of authorized
directories.

Example:

``` dotenv
RDA_ALLOWED_DATA_ROOTS=/home/user/data:/mnt/data
```

Requirements:

-   Reject paths outside authorized roots.
-   Resolve symbolic links before validating access.
-   Prevent path traversal.
-   Reject unsafe or unexpected file types.
-   Apply file-size limits.
-   Avoid following unauthorized symlinks.
-   Use read-only access for original input files.
-   Store outputs separately from original data.

## 5.3 Data Discovery

The data discovery engine should identify:

-   CSV.
-   TSV.
-   TXT.
-   XLSX.
-   RDS.
-   Other formats supported by registered importers.

For each file, the system should record:

-   File name.
-   File path.
-   File size.
-   File format.
-   Dimensions.
-   Column names.
-   Data types.
-   Missing values.
-   Candidate identifier columns.
-   Candidate sample columns.
-   Numeric distributions.
-   Possible data matrix type.

The system must distinguish between file identification and scientific
interpretation.

For example, a matrix containing non-negative integers may be a
candidate raw count matrix, but its origin and normalization history may
still require confirmation.

## 5.4 Project Data Workspace

Each project should have a controlled workspace.

Suggested structure:

``` text
projects/
└── GSE297974/
    ├── project.json
    ├── inputs/
    ├── metadata/
    ├── tasks/
    │   └── task_001/
    │       ├── context/
    │       ├── plan/
    │       ├── scripts/
    │       ├── logs/
    │       ├── outputs/
    │       └── provenance/
    └── reports/
```

Original data must remain unchanged.

Imported or copied files should be tracked by hashes and provenance
records.

------------------------------------------------------------------------

# 6. Agent Architecture

## 6.1 Architectural Overview

RDA should use a single-agent architecture with specialized backend
components and tools.

The architecture should be modular without introducing unnecessary
multi-agent complexity.

``` text
User
 │
 ▼
React Conversational Workspace
 │
 ▼
FastAPI Backend
 │
 ▼
Conversational Scientific Agent
 │
 ├── LLM Provider / Router
 ├── Intent Understanding
 ├── Conversation Manager
 ├── Context Extraction
 ├── Scientific Interview Engine
 ├── Task State Manager
 ├── Approval Controller
 └── Analysis Planner
        │
        ▼
    Tool Registry
        │
        ├── File Discovery
        ├── Data Inspection
        ├── Metadata Validation
        ├── Skill Discovery
        ├── Skill Loading
        ├── Script Generation
        └── Result Inspection
                │
                ▼
          Execution Controller
                │
                ▼
          Docker Runtime
                │
                ├── Python
                ├── R
                ├── Bioconductor
                └── Scientific Packages
                │
                ▼
          Scientific Results
                │
                ├── Validation
                ├── Visualization
                ├── Reports
                └── Provenance
```

## 6.2 Conversational Agent

The Agent is responsible for understanding user requests and
coordinating the workflow.

Responsibilities:

-   Parse user intent.
-   Determine task type.
-   Retrieve project context.
-   Identify missing scientific information.
-   Select appropriate tools.
-   Ask follow-up questions.
-   Update structured context.
-   Trigger planning.
-   Request approval.
-   Coordinate execution.
-   Explain results.

The Agent should not directly execute arbitrary code.

All operations must be performed through registered backend tools.

## 6.3 LLM Provider and Router

RDA must support a unified LLM interface.

Required providers:

-   Ollama.
-   OpenAI-compatible API providers.
-   Additional providers through extensible adapters.
-   Disabled/no-LLM mode for deterministic workflows and testing.

Suggested configuration:

``` dotenv
RDA_LLM_PROVIDER=ollama
RDA_LLM_BASE_URL=http://127.0.0.1:11434
RDA_LLM_MODEL=qwen2.5:14b
RDA_LLM_API_KEY=
```

The LLM should primarily perform:

-   Natural-language understanding.
-   Question generation.
-   Context extraction.
-   Analysis planning assistance.
-   Result explanation.
-   Report drafting.

The LLM must not be the sole authority for scientific validation.

All extracted information must pass schema and domain validation.

------------------------------------------------------------------------

# 7. Agent Task State Machine

## 7.1 Requirement

The Agent needs a persistent task state machine.

A task must be able to pause, resume, request information, undergo
correction, and restart validation.

Suggested states:

  State                         Meaning
  ----------------------------- ----------------------------------------------------
  created                       Task created
  understanding                 Understanding research request
  data_discovery                Inspecting files
  interview                     Collecting missing information
  context_validation            Validating scientific context
  planning                      Constructing analysis plan
  awaiting_plan_approval        Waiting for user approval
  plan_approved                 Analysis plan approved
  script_preparation            Preparing executable workflow
  awaiting_execution_approval   Waiting for execution approval
  executing                     Analysis running
  validating_results            Validating outputs
  completed                     Successfully completed
  failed                        Execution or validation failure
  blocked                       Scientific or technical requirements not satisfied
  cancelled                     User cancelled task

The state machine must enforce valid transitions.

For example:

``` text
created
  ↓
understanding
  ↓
data_discovery
  ↓
interview
  ↓
context_validation
  ↓
planning
  ↓
awaiting_plan_approval
  ↓
plan_approved
  ↓
script_preparation
  ↓
awaiting_execution_approval
  ↓
executing
  ↓
validating_results
  ↓
completed
```

The Agent must be able to return to interview or validation when a user
changes an important experimental-design field.

## 7.2 Persistent Task Context

The following information must survive application restarts:

-   Conversation history.
-   Task state.
-   Structured scientific context.
-   File references.
-   Data inspection results.
-   Analysis plan.
-   Approval records.
-   Script hashes.
-   Execution logs.
-   Output locations.
-   Provenance.

SQLite is sufficient for the initial release, provided that task and
context updates are transactional.

------------------------------------------------------------------------

# 8. Scientific Analysis Planning

## 8.1 Planning Requirements

After collecting the required information, the Agent must create a
structured analysis plan.

The plan should contain:

1.  Research objective.
2.  Input files.
3.  Data characteristics.
4.  Experimental design.
5.  Scientific assumptions.
6.  Proposed statistical methods.
7.  Selected Skills.
8.  Software and package versions.
9.  QC procedures.
10. Expected outputs.
11. Known limitations.
12. Validation criteria.

The plan must be understandable to a researcher and sufficiently precise
for deterministic execution.

## 8.2 Scientific Validation

Scientific validation must be independent of LLM reasoning.

For example, a DESeq2 workflow should check:

-   Input matrix contains appropriate raw counts.
-   Count values are non-negative integers.
-   Matrix orientation is correct.
-   Sample identifiers match metadata.
-   Experimental groups are defined.
-   Biological experimental units are identified.
-   Replicate structure is sufficiently supported.
-   Reference group is valid.
-   Model design is estimable.
-   Confounding variables are identified.
-   Required software and packages are available.

The validation engine must reject unsupported designs rather than
silently simplifying them.

## 8.3 Approval Boundaries

Two independent approvals are required.

**Approval 1 --- Analysis Plan Approval**

The user approves:

-   Experimental design.
-   Statistical method.
-   Contrast.
-   Normalization assumptions.
-   QC procedures.
-   Expected outputs.

**Approval 2 --- Execution Approval**

The user approves the actual executable analysis specification.

Approval must be bound to the relevant plan and code hashes.

Any material change to the plan, code, parameters, or input files must
invalidate the affected approval.

------------------------------------------------------------------------

# 9. Skill Engine

## 9.1 Plugin-driven Architecture

The Skill Engine remains a core part of RDA.

Skills must be independently discoverable, loadable, validated, and
executable through a standardized interface.

Suggested structure:

``` text
skills/
├── core/
├── bioinformatics/
│   ├── data-exploration/
│   ├── bulk-rnaseq/
│   ├── differential-expression/
│   ├── visualization/
│   └── enrichment-analysis/
├── statistics/
└── reporting/
```

## 9.2 Skill Specification

Each Skill must contain:

-   SKILL.md.
-   YAML metadata.
-   Input schema.
-   Workflow definition.
-   Restrictions.
-   Quality-control requirements.
-   Expected outputs.
-   Runtime requirements.
-   Version information.

A Skill should define what it can do and what it cannot do.

## 9.3 Skill Lifecycle

``` text
Skill Discovery
      ↓
Metadata Validation
      ↓
Skill Loading
      ↓
Input Validation
      ↓
Scientific Compatibility Check
      ↓
Execution Preparation
      ↓
Runtime Execution
      ↓
Output Validation
      ↓
Provenance Recording
```

Agent-generated Skills must remain drafts until validated and explicitly
approved by the user or administrator.

## 9.4 Initial Skill Catalog

Initial priorities:

  -----------------------------------------------------------------------
  Skill                               Purpose
  ----------------------------------- -----------------------------------
  Data Exploration                    Inspect datasets and identify data
                                      characteristics

  Bulk RNA-seq                        Bulk RNA-seq workflow

  Differential Expression             Statistical differential expression

  Visualization                       Scientific plots and figures

  Enrichment Analysis                 Functional enrichment

  Statistical Analysis                General statistical analysis

  Report Generation                   Reproducible scientific reporting
  -----------------------------------------------------------------------

A Skill description alone does not constitute an executable capability.
Every production Skill must have a tested execution implementation.

------------------------------------------------------------------------

# 10. R Execution Engine

## 10.1 Runtime Architecture

The R execution engine must isolate each scientific task.

The execution environment should be containerized.

Required components:

-   Docker.
-   R.  
-   Bioconductor.
-   renv.
-   Fixed runtime images.
-   Standardized input/output directories.
-   Structured logs.
-   Failure handling.
-   Resource limits.

## 10.2 Security Requirements

The runtime must:

-   Use a fixed server-controlled image.
-   Run as a non-root user.
-   Disable network access by default.
-   Use a read-only root filesystem.
-   Drop unnecessary Linux capabilities.
-   Enable no-new-privileges.
-   Apply CPU and memory limits.
-   Mount inputs read-only.
-   Mount outputs as writable.
-   Avoid exposing the Docker socket.
-   Reject arbitrary Docker flags from users.

The API must bind to localhost by default.

Authentication and authorization must be implemented before exposing RDA
to an external network.

## 10.3 Execution Lifecycle

``` text
Execution Request
      ↓
Approval Verification
      ↓
Input Hash Verification
      ↓
Runtime Preparation
      ↓
Container Creation
      ↓
Script Execution
      ↓
Log Collection
      ↓
Output Collection
      ↓
Scientific Result Validation
      ↓
Provenance Recording
      ↓
Task Completion
```

A successful process exit code does not prove that the scientific
analysis is valid.

------------------------------------------------------------------------

# 11. User Interface Implementation

## 11.1 Frontend Technology

-   React.
-   Vite.
-   TypeScript recommended.
-   Responsive layout.
-   Persistent project navigation.
-   Streaming conversation updates.

## 11.2 Chat Interface Requirements

The Chat component should support:

-   User messages.
-   Agent messages.
-   Tool execution messages.
-   Scientific interview questions.
-   Approval requests.
-   Progress updates.
-   Errors.
-   Result summaries.
-   File and report references.

The interface must distinguish ordinary Agent responses from actual tool
execution results.

For example:

"Inspecting data directory..." must be accompanied by a real backend
operation and its result.

The Agent must not claim that a file was inspected unless the backend
confirms it.

## 11.3 Dynamic Task Panel

The task panel should expose:

-   Current state.
-   Input files.
-   Experimental design.
-   Missing information.
-   Scientific warnings.
-   Analysis plan.
-   Approval state.
-   Execution progress.
-   Outputs.

The panel is a representation of backend state, not an independent form
that duplicates the context manager.

## 11.4 Forms and Structured Inputs

Forms are allowed only when they provide a genuine efficiency or safety
advantage.

Examples:

-   File selection where several files are ambiguous.
-   A table for reviewing complex sample-to-group assignments.
-   Explicit approval controls.
-   Parameter editing for advanced users.

They should not replace conversational interaction as the default.

------------------------------------------------------------------------

# 12. Backend API Design

The backend should expose versioned REST APIs.

Suggested endpoints:

  ----------------------------------------------------------------------------------------
  Endpoint                                 Method                  Purpose
  ---------------------------------------- ----------------------- -----------------------
  `/api/v1/projects`                       POST                    Create project

  `/api/v1/projects`                       GET                     List projects

  `/api/v1/projects/{id}`                  GET                     Retrieve project

  `/api/v1/projects/{id}/inspect-path`     POST                    Inspect authorized
                                                                   directory

  `/api/v1/tasks`                          POST                    Create task

  `/api/v1/tasks/{id}`                     GET                     Retrieve task

  `/api/v1/tasks/{id}/messages`            POST                    Send conversational
                                                                   message

  `/api/v1/tasks/{id}/context`             GET                     Retrieve structured
                                                                   context

  `/api/v1/tasks/{id}/plan`                GET                     Retrieve analysis plan

  `/api/v1/tasks/{id}/approve-plan`        POST                    Approve plan

  `/api/v1/tasks/{id}/approve-execution`   POST                    Approve execution

  `/api/v1/tasks/{id}/execute`             POST                    Start approved
                                                                   execution

  `/api/v1/tasks/{id}/logs`                GET                     Retrieve execution logs

  `/api/v1/tasks/{id}/results`             GET                     Retrieve results
  ----------------------------------------------------------------------------------------

Streaming updates should be implemented using Server-Sent Events or
WebSockets.

For the initial release, Server-Sent Events are sufficient for one-way
execution and status updates.

The API must validate all incoming requests and enforce task-level
permissions.

------------------------------------------------------------------------

# 13. Data Model

The initial database should use SQLite.

Suggested core entities:

  Entity                Purpose
  --------------------- -----------------------------
  Project               Scientific project
  ProjectFile           Registered project files
  Task                  Analysis task
  ConversationMessage   Conversation history
  ScientificContext     Structured scientific facts
  ContextRevision       Context version history
  DataInspection        Inspection results
  Skill                 Registered Skill metadata
  AnalysisPlan          Proposed analysis
  ApprovalRecord        Approval history
  Execution             Runtime execution record
  ExecutionLog          Logs
  Artifact              Output files
  ProvenanceRecord      Reproducibility metadata

Important relationships:

-   One project can contain multiple tasks.
-   One task can have multiple conversation messages.
-   One task can have multiple context revisions.
-   One task can have multiple plans, but only a current valid plan.
-   One plan can have multiple approval records.
-   One task can have multiple execution attempts.
-   Each execution can generate multiple artifacts.

The system should use immutable records for important approval and
execution events.

------------------------------------------------------------------------

# 14. Scientific Result Validation and Reporting

## 14.1 Result Validation

Each Skill must define expected outputs and validation criteria.

For Bulk RNA-seq, validation should include:

-   Input validation report.
-   Sample metadata validation.
-   Library size summary.
-   Normalization information.
-   QC outputs.
-   Differential expression results.
-   Statistical warnings.
-   Software versions.
-   Execution provenance.

## 14.2 Initial Bulk RNA-seq Scope

The first validated workflow should support:

-   Gene-by-sample raw integer count matrices.
-   User-confirmed two-group unpaired designs.
-   At least three independent biological experimental units per group
    under the initial conservative policy.
-   DESeq2 median-ratio normalization.
-   Optional estimable batch covariate.
-   A defined reference group and contrast.

Initial unsupported designs must be rejected with clear explanations,
including:

-   Paired or repeated-measures designs.
-   Complex factorial designs.
-   Unresolved confounding.
-   Unsupported spike-in normalization.
-   Unsupported input data scales.

These limitations should be expanded only after a scientifically
validated implementation is available.

## 14.3 Report Generation

The initial report should use Quarto.

Reports should include:

1.  Research objective.
2.  Input dataset description.
3.  Experimental design.
4.  Analysis methodology.
5.  QC results.
6.  Statistical results.
7.  Figures.
8.  Interpretation.
9.  Limitations.
10. Software and package versions.
11. Reproducibility information.

The report must distinguish statistical observations from biological
interpretations and hypotheses.

------------------------------------------------------------------------

# 15. Privacy, Security and Data Governance

Security is a core architectural requirement.

## 15.1 Data Privacy

-   Original scientific data should remain local by default.
-   LLM prompts should contain metadata-only context by default.
-   Raw expression matrices must not be sent to cloud LLM providers
    unless explicitly authorized.
-   API keys must be stored securely.
-   Sensitive file paths and secrets must not appear in ordinary logs.
-   Project-level data access must be controlled.

## 15.2 Tool Security

All tools must use registered backend interfaces.

The Agent must not have unrestricted access to:

-   Host shell.
-   Docker socket.
-   Arbitrary filesystem paths.
-   Arbitrary network destinations.
-   Arbitrary container images.

## 15.3 Approval and Audit

The system must record:

-   User approval.
-   Plan version.
-   Script hash.
-   Input file hashes.
-   Runtime image digest.
-   Execution parameters.
-   Start and end time.
-   Execution status.
-   Output artifact hashes.

------------------------------------------------------------------------

# 16. Development Technology Stack

  -----------------------------------------------------------------------
  Layer                   Technology              Responsibility
  ----------------------- ----------------------- -----------------------
  Frontend                React + Vite            Conversational
                                                  Workspace

  Backend                 Python + FastAPI        API and application
                                                  logic

  Agent                   Single-agent            Task understanding and
                          architecture            orchestration

  LLM                     Ollama /                Language reasoning
                          OpenAI-compatible API   

  Database                SQLite initially        Project and task
                                                  persistence

  Skills                  Markdown + YAML +       Extensible scientific
                          Python                  capabilities

  R Runtime               Docker                  Isolated analysis

  Statistics              R / Bioconductor        Scientific computation

  Environment             renv                    R dependency management

  Reporting               Quarto                  Reproducible reports

  Testing                 pytest + frontend tests Quality assurance

  Deployment              Ubuntu + Docker Compose Local deployment
  -----------------------------------------------------------------------

The architecture should preserve clear boundaries between the Agent,
Skill Engine, execution engine, and user interface.

------------------------------------------------------------------------

# 17. Formal Development Roadmap: M0--M6

The original M0--M6 roadmap remains the official development structure.

The conversational product direction must be implemented within these
milestones without changing their numbering or original meaning.

## M0 --- Project Foundation

**Objective:** Establish a reproducible development environment.

Scope:

-   GitHub repository.
-   Python project structure.
-   Ubuntu development environment.
-   Docker.
-   R environment.
-   Frontend and backend project structure.
-   Configuration management.
-   Logging.
-   Documentation.

Deliverable:

A reproducible development environment that can be installed and started
locally.

Acceptance criteria:

-   Backend starts successfully.
-   Frontend starts successfully.
-   Python dependencies install.
-   Docker runtime can be built.
-   Configuration is separated from source code.

## M1 --- R Execution Engine

**Objective:** Build a reliable and isolated R execution engine.

Scope:

-   Python-to-Rscript execution.
-   Docker isolation.
-   Input/output management.
-   Logging.
-   Failure handling.
-   Runtime configuration.
-   Execution provenance.

Deliverable:

A standalone R execution engine capable of executing approved scientific
scripts.

Acceptance criteria:

-   R scripts execute inside Docker.
-   Logs are captured.
-   Failures are reported.
-   Outputs are collected.
-   Input files remain unchanged.
-   Runtime versions are recorded.

## M2 --- Skill Engine

**Objective:** Build an extensible scientific Skill framework.

Scope:

-   SKILL.md.
-   YAML metadata.
-   Skill discovery.
-   Skill loading.
-   Skill matching.
-   Input validation.
-   Plugin interfaces.
-   Skill registration and validation.

Deliverable:

A standardized Skill system.

Acceptance criteria:

-   Skills can be discovered.
-   Invalid Skills are rejected.
-   Draft Skills cannot execute.
-   Compatible Skills can be selected.
-   Each executable Skill has a defined runtime and output contract.

## M3 --- Agent Core

**Objective:** Develop the conversational scientific Agent.

Scope:

-   LLM Provider and Router.
-   Task understanding.
-   Intent classification.
-   Analysis planning.
-   Context extraction.
-   Scientific interview engine.
-   Task state machine.
-   Approval controller.
-   Execution controller.
-   Tool registry.
-   Persistent conversation context.

This milestone is the primary intelligence layer of the product.

Deliverable:

An Agent capable of understanding scientific tasks, collecting missing
information conversationally, generating plans, and coordinating
approved execution.

Acceptance criteria:

-   User can describe a task using natural language.
-   Agent can identify the task type.
-   Agent can inspect and retrieve project context through tools.
-   Agent can ask targeted scientific questions.
-   Agent can extract and persist structured information.
-   Agent can identify missing required fields.
-   Agent can generate a validated analysis plan.
-   Agent cannot bypass required approval.
-   Task state survives application restarts.

## M4 --- User Interface

**Objective:** Build the conversational research Workspace.

Scope:

-   Chat.
-   Project Management.
-   File Access.
-   File Upload.
-   Analysis Plan Viewer.
-   Scientific Context Viewer.
-   Code Review.
-   Approval Controls.
-   Execution Progress.
-   Results Viewer.

The interface must be conversation-first.

Deliverable:

A usable conversational Web Application.

Acceptance criteria:

-   Users can create projects.
-   Users can initiate tasks through Chat.
-   Users can specify authorized local directories.
-   Agent responses and tool results are distinguishable.
-   Context updates appear in the Workspace.
-   Users can review and approve plans.
-   Users can inspect execution progress and results.

## M5 --- Bioinformatics Skills

**Objective:** Implement validated bioinformatics capabilities.

Initial priorities:

1.  Data Exploration.
2.  Bulk RNA-seq.
3.  Differential Expression.
4.  Visualization.
5.  Enrichment Analysis.

Deliverable:

A set of executable and validated bioinformatics Skills.

Acceptance criteria:

-   Each Skill has a standardized interface.
-   Each Skill has documented input requirements.
-   Each Skill has scientific validation rules.
-   Each Skill has automated tests.
-   Each Skill produces reproducible outputs.
-   Unsupported analysis designs are rejected.

## M6 --- Testing & Release

**Objective:** Release R-Discovery Agent v0.1.

Scope:

-   Test datasets.
-   Automated tests.
-   Scientific result validation.
-   Integration tests.
-   Docker Compose.
-   User documentation.
-   Installation instructions.
-   Release packaging.

Deliverable:

R-Discovery Agent v0.1.

Acceptance criteria:

-   A clean Ubuntu installation is documented.
-   The complete application can be started locally.
-   A supported scientific task can be completed end-to-end.
-   Results pass predefined validation checks.
-   Errors are traceable.
-   Execution is reproducible.
-   User documentation is complete.

------------------------------------------------------------------------

# 18. Testing Strategy

Testing must cover three independent dimensions.

## 18.1 Software Engineering Tests

-   Unit tests.
-   API tests.
-   Context extraction tests.
-   State transition tests.
-   Tool permission tests.
-   Skill loading tests.
-   Runtime integration tests.
-   Frontend interaction tests.

## 18.2 Agent Behavior Tests

Test scenarios:

1.  User provides complete information in the initial message.
2.  User provides incomplete information.
3.  User provides multiple fields in one response.
4.  User corrects a previous answer.
5.  User changes the data directory.
6.  User requests an unsupported analysis.
7.  User attempts to bypass approval.
8.  User interrupts an executing task.
9.  Application restarts during an interview.
10. Application restarts during execution.

The Agent must behave consistently and preserve valid task state.

## 18.3 Scientific Validation Tests

Use known test datasets with expected results.

Test:

-   Raw count validation.
-   Sample matching.
-   Experimental design validation.
-   Contrast definition.
-   Differential expression output.
-   QC generation.
-   Statistical result consistency.
-   Reproducibility.

A scientifically invalid workflow must fail even if the code itself can
execute.

------------------------------------------------------------------------

# 19. Deployment Architecture

## 19.1 Initial Deployment

The first release should be local-first.

``` text
Ubuntu Workstation
│
├── RDA Frontend
│   └── React + Vite
│
├── RDA Backend
│   └── FastAPI
│
├── SQLite
│
├── Project Workspace
│
├── LLM Provider
│   ├── Ollama
│   └── Optional Cloud API
│
└── Docker
    └── Scientific Runtime
        ├── R
        ├── Bioconductor
        └── Analysis Packages
```

The frontend and backend should initially bind to localhost.

The scientific runtime should not require unrestricted internet access
during execution.

Dependencies should be installed and validated during runtime image
construction.

## 19.2 Installation Requirements

The release must provide:

-   Environment prerequisite checks.
-   Installation script.
-   Python dependency installation.
-   Frontend dependency installation.
-   Docker image build instructions.
-   LLM configuration instructions.
-   Startup script.
-   Health-check endpoint.
-   Troubleshooting guide.
-   Sample project and test dataset.

A clean installation must be tested on an Ubuntu environment rather than
relying solely on the developer's existing environment.

------------------------------------------------------------------------

# 20. Versioning and Release Strategy

The original project versions and milestone definitions should remain
traceable.

The existing rc4 codebase is the starting technical baseline.

The conversational product upgrade should be treated as a versioned
evolution of that codebase.

Recommended development sequence:

-   Baseline: v0.1.0-rc4.
-   Conversational interface prototype.
-   Conversational context and interview engine.
-   Persistent Agent task state.
-   Local data discovery integration.
-   Controlled tool execution.
-   Conversational Workspace integration.
-   Integrated release candidate.

A version should only be considered release-ready when its documented
acceptance criteria have been tested.

The existence of an API endpoint, UI component, or mocked tool result
must not be interpreted as evidence that the corresponding scientific
capability works end-to-end.

------------------------------------------------------------------------

# 21. Key Engineering Decisions

The following decisions should be treated as architectural constraints
unless explicitly revised.

  Topic                       Decision
  --------------------------- ------------------------------------------
  Agent architecture          Single Agent
  Primary interaction         Natural-language conversation
  User interface              Chat + Workspace
  Deployment                  Ubuntu-first
  Backend                     Python + FastAPI
  Frontend                    React + Vite
  Database                    SQLite for MVP
  LLM                         Hybrid local/cloud Provider architecture
  Data access                 Authorized local directories
  Scientific execution        Docker-isolated
  Analysis framework          R / Bioconductor
  Skill architecture          Plugin-driven
  Planning approval           Required
  Execution approval          Required
  Raw data sent to LLM        Prohibited by default
  Arbitrary shell execution   Prohibited
  Scientific validation       Deterministic validation layer
  Reporting                   Quarto
  Formal roadmap              M0--M6 unchanged

------------------------------------------------------------------------

# 22. Priority Implementation Order

Although M0--M6 define the formal roadmap, the following implementation
order is recommended within the existing milestones.

### Priority 1 --- Make the Agent genuinely conversational

The user must be able to complete the experimental-design interview
entirely through Chat.

This includes context extraction, persistence, missing-information
detection, and correction handling.

### Priority 2 --- Establish reliable local data access

The Agent must discover and inspect files in authorized local
directories.

This is essential to the intended Claude Code-like experience.

### Priority 3 --- Establish the Agent task state machine

The Agent must know what has happened, what is missing, what has been
approved, and what should happen next.

### Priority 4 --- Connect real tools and Skills

The Agent must call actual backend functions rather than generating
descriptions of operations it has not performed.

### Priority 5 --- Integrate controlled execution

Analysis execution must remain isolated, auditable, and
approval-controlled.

### Priority 6 --- Build the complete Workspace

The frontend should provide a unified conversational interface with
transparent task and execution context.

### Priority 7 --- Expand scientific capabilities

Only after the architecture is stable should additional analysis Skills
be introduced.

------------------------------------------------------------------------

# 23. Definition of Done: The Target RDA Experience

The product should not be considered successful merely because it can
display a chat window or call an LLM.

The following end-to-end scenario defines the minimum target experience.

**User:**

> I want to analyze the RNA-seq data in `/home/user/data/GSE297974/`.
> Please compare WTKO and KQKO.

**RDA:**

1.  Understands that this is a Bulk RNA-seq differential expression
    task.
2.  Checks whether the specified directory is authorized.
3.  Inspects the directory and discovers relevant files.
4.  Reads the candidate count matrix and metadata.
5.  Identifies the matrix structure and potential data type.
6.  Determines which experimental facts are already established.
7.  Asks the user for missing experimental-design information.
8.  Converts the answers into structured context.
9.  Validates the experimental design.
10. Identifies whether the current DESeq2 Skill supports the design.
11. Produces an analysis plan.
12. Requests plan approval.
13. Prepares the deterministic analysis script.
14. Requests execution approval.
15. Runs the analysis in an isolated Docker runtime.
16. Collects logs and validates outputs.
17. Generates QC figures, differential expression tables, and reports.
18. Explains the results and scientific limitations.
19. Saves all outputs and provenance in the project Workspace.

The user should be able to complete this workflow primarily through
natural-language interaction.

The user should not need to manually navigate multiple configuration
pages or repeatedly enter information that the Agent has already
established.

------------------------------------------------------------------------

# 24. Final Product Definition

R-Discovery Agent is a conversational scientific research agent that
connects natural-language research objectives with real scientific data,
validated computational methods, and reproducible execution
environments.

Its purpose is not simply to generate code.

Its purpose is to help researchers move from a scientific question to a
validated computational analysis.

The product must combine:

-   The conversational and tool-oriented interaction model of modern
    coding agents.
-   The scientific rigor of bioinformatics and statistical analysis
    software.
-   The reproducibility of controlled computational workflows.
-   The flexibility of a plugin-based Skill architecture.
-   The transparency and safety of human-supervised scientific
    execution.

**Final product principle:**

> The researcher should focus on the scientific question. RDA should
> take responsibility for understanding the task, inspecting the data,
> collecting the necessary experimental information, planning the
> analysis, coordinating the tools, and executing the approved workflow
> --- while keeping every scientific assumption, decision, and result
> transparent and reproducible.

**End of Specification**
