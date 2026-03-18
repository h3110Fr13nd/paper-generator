import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables
load_dotenv(Path(__file__).parent.parent / '.env')
api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    raise ValueError("GEMINI_API_KEY environment variable not found.")
os.environ["GEMINI_API_KEY"] = api_key
os.environ["GOOGLE_API_KEY"] = api_key
os.environ["OPENAI_API_KEY"] = "sk-dummy1234567890abcdefghijklmnopqrstuvwxyz"

from crewai import Agent, Task, Crew, Process, LLM


# 1. LLM with native Google Search via LiteLLM
llm = LLM(
    model="gemini/gemini-3.1-pro-preview",
    temperature=0.7,
    tools=[{"googleSearch": {}}]
)

# Also a plain LLM for editing tasks that don't need search (avoids search tool call noise)
llm_plain = LLM(
    model="gemini/gemini-3.1-pro-preview",
    temperature=0.8,
)

# ──────────────────────────────────────────────────────────────
# 2. Load prompt files from prompts/ directory
# ──────────────────────────────────────────────────────────────
PROMPTS_DIR = Path(__file__).parent / "prompts"

def load_prompt(filename: str) -> str:
    path = PROMPTS_DIR / filename
    if path.exists():
        return path.read_text(encoding="utf-8")
    return ""

detector_prompts = [
    load_prompt("detector_1.txt"),
    load_prompt("detector_2.txt"),
    load_prompt("detector_3.txt"),
]
humanizer_prompts = [
    load_prompt("humanizer_1.txt"),
    load_prompt("humanizer_2.txt"),
    load_prompt("humanizer_3.txt"),
]

# ──────────────────────────────────────────────────────────────
# 3. Gather project context
# ──────────────────────────────────────────────────────────────
def gather_context():
    """
    Gather all meaningful source files, respecting .gitignore and skipping
    known heavy non-source directories (venvs, vendor jars, generated reports).
    No character limit — the full source is fed to the model.
    """
    import subprocess

    # Scan ONLY the tool source folder — nothing else is relevant for the paper
    parent_dir = Path(__file__).parent.parent / 'cis_hardening_tool'
    context = ""

    # Directories that are never useful for a research paper
    skip_dir_names = {
        '.git', '.venv', 'venv', '__pycache__',
        'node_modules', 'dist', 'build',
        '.mypy_cache', '.pytest_cache', '.ruff_cache',
        'jre',          # CIS-CAT bundled JRE (~61 MB)
        'lib',          # CIS-CAT/vendor jars inside tools/
        'logs',         # runtime scan logs
    }

    # File extensions that are noise for a research paper context
    skip_extensions = {
        # Compiled / binary
        '.pyc', '.pyo', '.so', '.o', '.a', '.dll', '.exe', '.bin', '.whl',
        # Media
        '.jpg', '.jpeg', '.png', '.gif', '.ico', '.svg', '.bmp', '.webp',
        '.mp3', '.mp4', '.wav', '.ogg',
        # Documents / archives
        '.pdf', '.zip', '.tar', '.gz', '.bz2', '.xz', '.rar', '.jar',
        # Databases
        '.db', '.sqlite', '.sqlite3',
        # Lock / generated noise
        '.lock',
        # Log files
        '.log', '.jsonl',
    }

    # Directory path fragments to always skip regardless of name match
    skip_path_fragments = {
        'reports',              # generated scan report dumps
        'tools/ciscat',         # vendor CIS-CAT bundle
        'paper_generator',      # this script's own folder — not part of the tool
    }

    for file_path in sorted(parent_dir.rglob('*')):
        if not file_path.is_file():
            continue

        try:
            rel = file_path.relative_to(parent_dir)
        except ValueError:
            continue  # symlink resolves outside of parent_dir — skip
        rel_str = rel.as_posix()

        # Skip heavy/irrelevant directory trees
        if any(part in skip_dir_names for part in file_path.parts):
            continue
        if any(frag in rel_str for frag in skip_path_fragments):
            continue

        # Skip noisy file types
        if file_path.suffix.lower() in skip_extensions:
            continue

        # Honour .gitignore
        try:
            result = subprocess.run(
                ['git', 'check-ignore', '-q', str(file_path)],
                cwd=str(parent_dir),
                capture_output=True,
            )
            if result.returncode == 0:
                continue
        except FileNotFoundError:
            pass

        # Skip extremely large single files (>500 KB) — generated/vendor
        try:
            if file_path.stat().st_size > 512_000:
                print(f"  [skip large file] {rel_str} ({file_path.stat().st_size // 1024} KB)")
                continue
        except OSError:
            continue

        try:
            content = file_path.read_text(encoding='utf-8')
            context += f"\n--- {rel_str} ---\n{content}\n"
        except Exception:
            pass  # skip unreadable / non-UTF-8 files

    # Cap at ~600k tokens (800k chars) to stay under the 1M/min paid-tier quota
    TOKEN_CHAR_CAP = 800_000
    if len(context) > TOKEN_CHAR_CAP:
        print(f"  [context] Trimmed from {len(context):,} to {TOKEN_CHAR_CAP:,} chars to respect rate limits.")
        context = context[:TOKEN_CHAR_CAP]
    return context



# ──────────────────────────────────────────────────────────────
# 4. Main
# ──────────────────────────────────────────────────────────────
def main():
    print("Gathering project context...")
    context = gather_context()
    print(f"Gathered {len(context)} characters of context.")

    # ── Agents ────────────────────────────────────────────────

    researcher = Agent(
        role="Comprehensive Academic Researcher",
        goal="Compile deep academic and technical understanding of the project from both the codebase and online sources.",
        backstory=(
            "An elite cybersecurity researcher studying the 'CIS Hardening Sentinel'. "
            "You combine deep code analysis with live web research on OpenSCAP, Lynis, and CIS-CAT "
            "to build a thorough, citable understanding of the landscape. "
            "You never cite internal code by name — only the abstract ideas."
        ),
        verbose=True,
        allow_delegation=False,
        llm=llm,  # needs search
    )

    structural_architect = Agent(
        role="Academic Structure Editor",
        goal=(
            "Shape the research into a well-flowing academic paper without forcing a rigid template. "
            "Let the narrative drive the section order, not a checklist."
        ),
        backstory=(
            "An experienced editor for IEEE and ACM journals. You insist on clarity, logical progression, "
            "and a strong abstract — but you let the content breathe. You judge structure by how well "
            "it guides the reader, not by whether every predetermined header appears. "
            "You always ensure at least one conceptual Mermaid diagram is present."
        ),
        verbose=True,
        allow_delegation=False,
        llm=llm_plain,
    )

    peer_reviewer = Agent(
        role="Blind Academic Peer Reviewer",
        goal=(
            "Audit the paper against online academic standards for top-tier cybersecurity venues "
            "and produce an actionable defect list."
        ),
        backstory=(
            "A brutal but fair double-blind reviewer. You search Google for what makes a high-impact "
            "systems security paper and methodically compare the draft against those standards. "
            "You flag weak motivation, missing negative results, vague evaluation, and any section "
            "that reads like a product brochure."
        ),
        verbose=True,
        allow_delegation=False,
        llm=llm,  # needs search
    )

    ai_detector = Agent(
        role="AI Content Forensics Analyst",
        goal=(
            "Run the draft through multiple specialized AI-detection lenses and produce a precise "
            "list of sections that would be flagged by GPTZero, Turnitin, or Originality.AI."
        ),
        backstory=(
            "A forensic AI-content analyst who knows exactly what statistical signatures AI detectors "
            "look for. You apply three independent detection frameworks sequentially to be thorough — "
            "each catching different flavors of AI tell-tales. "
            "You produce a numbered list of exact quotes with the specific violation explained."
        ),
        verbose=True,
        allow_delegation=False,
        llm=llm_plain,
    )

    humanizer = Agent(
        role="Human Voice Synthesizer",
        goal=(
            "Erase every AI detection flag and rewrite the paper so it reads like a real human "
            "researcher wrote it under deadline pressure — opinionated, slightly imperfect, and alive."
        ),
        backstory=(
            "A 15-year veteran of academic ghost-writing. You wield three distinct humanization "
            "frameworks sequentially: stylistic voice injection, entropy/burstiness maximization, "
            "and Originality.AI-targeted rewriting. "
            "You refuse generic transitions, sterile passive voice, and meaningless buzzwords. "
            "WebSockets, real-time streaming, and any internal code names are categorically forbidden."
        ),
        verbose=True,
        allow_delegation=False,
        llm=llm_plain,
    )

    # ── Tasks ─────────────────────────────────────────────────

    research_task = Task(
        description=(
            "You are writing the research material for a COMPREHENSIVE, PUBLICATION-GRADE academic paper. "
            "Shallow summaries are unacceptable. The output must be exhaustive.\n\n"
            "Use Google Search to examine OpenSCAP's resource profile, Lynis's proprietary log format "
            "limits, and CIS-CAT's JRE deployment friction — then frame the project as an architectural "
            "solution to these gaps.\n\n"
            "CRITICAL CONSTRAINTS:\n"
            "- CLOSED SOURCE: zero file names, function names, or variable names may appear.\n"
            "- Abstract all concepts architecturally.\n\n"
            "YOU MUST COVER ALL OF THE FOLLOWING IN DEEP DETAIL — do not skip or summarise any:\n\n"
            "1. BACKGROUND & MOTIVATION\n"
            "   - Why CIS Benchmarks matter; the operational pain of managing heterogeneous fleets\n"
            "   - Specific limitations of OpenSCAP (memory, XML size), Lynis (schema), CIS-CAT (JRE deps)\n"
            "   - Real data where possible: benchmark sizes, memory usage figures, timing\n\n"
            "2. FULL SYSTEM ARCHITECTURE\n"
            "   - Every major subsystem and its responsibility\n"
            "   - How they interact with each other and with the underlying OS\n"
            "   - The orchestration flow from startup to report generation\n\n"
            "3. TOOLMANAGER — BLOCK-LEVEL (MANDATORY):\n"
            "   a) Plain-English: HOW it detects the OS, what package manager it picks, "
            "what happens when a dependency is missing, and when it re-verifies after install.\n"
            "   b) Step-by-step algorithmic block (pseudocode style, no real code) showing: "
            "OS fingerprint → dependency map → binary check → provisioning → re-verify.\n"
            "   c) PRIVILEGE ESCALATION: when the tool runs as a non-root user, describe EXACTLY "
            "how it detects insufficient privileges, how it escalates (interactive sudo prompt or "
            "pre-authorized credential injection), and what it does if escalation fails.\n\n"
            "4. XML PARSING PIPELINE\n"
            "   - Why DOM parsing fails (OOM on large ARF files)\n"
            "   - The streaming/iterative approach and how it keeps memory flat\n"
            "   - Data normalization into a unified schema\n"
            "   - Concurrency controls (WAL, backoff) for the embedded data store\n\n"
            "5. CROSS-PLATFORM INSTALLATION COMPLEXITY\n"
            "   - Specific challenges per OS family: Debian-based, RHEL-based, Alpine (musl/busybox), Windows\n"
            "   - How package manager differences (APT vs DNF vs APK vs MSI) are abstracted\n"
            "   - Anti-virus and EDR false-positive challenges on Windows\n"
            "   - JVM version management for CIS-CAT across Java 8/11/17\n\n"
            "6. TESTING METHODOLOGY (comprehensive)\n"
            "   - Unit testing approach for each subsystem\n"
            "   - Integration testing strategy (Docker containers, VM snapshots)\n"
            "   - What specific distributions/versions were tested\n"
            "   - Any failures encountered during testing and how they were resolved\n"
            "   - Performance benchmarking: parsing times, memory usage, concurrency stress tests\n\n"
            "7. EVALUATION RESULTS\n"
            "   - Quantitative: execution times, memory footprint, failure rates per distro\n"
            "   - Qualitative: operational improvement vs manual tooling\n"
            "   - Limitations discovered during evaluation\n\n"
            "8. DISCUSSION\n"
            "   - Design trade-offs made (e.g., data fidelity vs normalization)\n"
            "   - Security implications of automated privilege escalation\n"
            "   - Air-gapped network limitations\n"
            "   - What the team would do differently next time\n\n"
            "TARGET LENGTH: The research material must be substantial enough to form a 4000+ word paper.\n\n"
            "PROJECT CONTEXT:\n" + context
        ),
        expected_output=(
            "Exhaustive research material covering all 8 sections above with quantitative data, "
            "explicit ToolManager block-level analysis (both prose and algorithmic), privilege "
            "escalation description, testing methodology, and honest discussion of limitations. "
            "Minimum depth: 3500 words of research notes."
        ),
        agent=researcher,
    )

    structure_task = Task(
        description=(
            "Take the exhaustive research material and shape it into a LONG, COMPREHENSIVE academic paper. "
            "The paper must be at least 4000 words. Do NOT condense, summarize, or cut content. Expand where thin.\n\n"
            "MANDATORY SECTIONS (all must appear, well-developed):\n"
            "1. Abstract — 200+ words, specific claims, quantitative where possible\n"
            "2. Introduction — establishes the real-world pain and our proposed solution (400+ words)\n"
            "3. Background & Related Work — genuine comparative discussion of OpenSCAP, Lynis, CIS-CAT "
            "with specific technical limitations, not just a name-drop (500+ words)\n"
            "4. System Architecture — full description of every subsystem, their interactions, "
            "the orchestration flow (600+ words)\n"
            "5. The Dependency Manager — BOTH word-level AND algorithmic block-level description of "
            "how it verifies tools, provisions missing ones, and handles privilege escalation (400+ words + diagram)\n"
            "6. XML Parsing Pipeline — streaming approach, memory management, data normalization, "
            "concurrency control with WAL and backoff (400+ words)\n"
            "7. Cross-Platform Installation Complexity — per-OS challenges (Debian/RHEL/Alpine/Windows), "
            "EDR conflicts, JVM version management (400+ words)\n"
            "8. Testing Strategy — unit, integration, Docker/VM-based testing, what failed, "
            "what distros were covered (400+ words)\n"
            "9. Evaluation & Results — tables with quantitative data (exec times, memory, failure rates), "
            "qualitative assessments (400+ words)\n"
            "10. Discussion — trade-offs, security implications, limitations, lessons learned (300+ words)\n"
            "11. Conclusion & Future Work (200+ words)\n"
            "12. References — real, plausible academic citations\n\n"
            "DIAGRAMS: Include at least TWO Mermaid diagrams:\n"
            "- One for the ToolManager decision flow\n"
            "- One for the XML parsing/normalization pipeline\n\n"
            "FORMAT: Clean Markdown. Academic but natural. NOT a product manual."
        ),
        expected_output=(
            "A complete, 4000+ word Markdown research paper with all 12 sections fully developed, "
            "two or more Mermaid diagrams, quantitative evaluation tables, and natural academic tone."
        ),
        agent=structural_architect,
    )

    critique_task = Task(
        description=(
            "Perform a rigorous peer review of the structured paper.\n\n"
            "Step 1: Use Google Search to look up 'essential components of a high-impact systems security research paper' "
            "and 'what makes a strong USENIX Security or IEEE S&P paper'. Note what they say.\n\n"
            "Step 2: Compare those findings against the draft. Specifically check:\n"
            "- Is the threat model or motivation sufficiently grounded?\n"
            "- Does the ToolManager section have BOTH word-level and block-level explanations?\n"
            "- Is the privilege escalation mechanism presented clearly?\n"
            "- Are there any claims made without backing (evaluation data, cited prior work)?\n"
            "- Are there sections that read like marketing copy or a product manual?\n\n"
            "Step 3: Output a numbered list of strict, actionable defects. "
            "Quote the offending text and explain what should replace it."
        ),
        expected_output=(
            "A numbered list of actionable critiques with exact quotes from the draft "
            "and specific instructions for improvement."
        ),
        agent=peer_reviewer,
    )

    # Build the AI detection task using all 3 detector prompts concatenated
    detection_framework = "\n\n═══ DETECTION FRAMEWORK 1 ═══\n" + detector_prompts[0] + \
                          "\n\n═══ DETECTION FRAMEWORK 2 ═══\n" + detector_prompts[1] + \
                          "\n\n═══ DETECTION FRAMEWORK 3 ═══\n" + detector_prompts[2]

    ai_detection_task = Task(
        description=(
            "Apply the following THREE independent AI-detection frameworks to the research paper draft. "
            "Run each framework completely before moving to the next. "
            "After all three, consolidate the findings into a single, prioritized list of offending sections.\n\n"
            + detection_framework +
            "\n\n(The current draft is your context from previous tasks.)"
        ),
        expected_output=(
            "A consolidated, prioritized list of AI-detected passages with: "
            "the exact quoted text, the framework that flagged it, and why it fails human inspection."
        ),
        agent=ai_detector,
    )

    # Build humanizer task using all 3 humanizer prompt frameworks
    humanization_framework = "\n\n═══ HUMANIZATION FRAMEWORK 1 ═══\n" + humanizer_prompts[0] + \
                             "\n\n═══ HUMANIZATION FRAMEWORK 2 ═══\n" + humanizer_prompts[1] + \
                             "\n\n═══ HUMANIZATION FRAMEWORK 3 ═══\n" + humanizer_prompts[2]

    humanizer_task = Task(
        description=(
            "You have the full paper draft AND the AI-detection report AND the peer-review critique from prior agents.\n\n"
            "PHASE 1 — Apply peer review fixes: Address every numbered critique from the peer reviewer.\n\n"
            "PHASE 2 — Apply humanization using these three sequential frameworks:\n"
            + humanization_framework +
            "\n\nPHASE 3 — Final sweep:\n"
            "- Verify ZERO mentions of WebSockets, real-time logs, or live streaming.\n"
            "- Verify ZERO file paths, function names, or internal code identifiers.\n"
            "- Verify the paper flows naturally — no rigid bullet-point sections masquerading as prose.\n\n"
            "Output the COMPLETE final paper in clean Markdown. This is the production output."
        ),
        expected_output=(
            "The complete, final research paper in Markdown. "
            "Human-voiced, academically rigorous, containing the ToolManager block-level breakdown "
            "and privilege escalation description, with at least one Mermaid diagram. "
            "Must pass all three AI-detection frameworks."
        ),
        agent=humanizer,
    )

    # ── Crew ──────────────────────────────────────────────────

    paper_crew = Crew(
        agents=[researcher, structural_architect, peer_reviewer, ai_detector, humanizer],
        tasks=[research_task, structure_task, critique_task, ai_detection_task, humanizer_task],
        process=Process.sequential,
        verbose=True,
    )

    import time
    from google.genai.errors import ClientError

    print("\nKicking off 5-stage CrewAI pipeline...")
    for attempt in range(1, 4):
        try:
            final_output = paper_crew.kickoff()
            break
        except ClientError as exc:
            if '429' in str(exc) and attempt < 3:
                wait = 35 * attempt
                print(f"\n⏳ Rate limit hit (attempt {attempt}/3). Waiting {wait}s before retry...")
                time.sleep(wait)
            else:
                raise

    from datetime import datetime

    output_text = str(final_output)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # Always write the canonical latest version
    output_path = Path(__file__).parent / "research_paper.md"
    output_path.write_text(output_text, encoding="utf-8")
    print(f"\n✅ Final paper saved to: {output_path}")

    # Save a versioned copy so every run is comparable
    versions_dir = Path(__file__).parent / "versions"
    versions_dir.mkdir(exist_ok=True)
    versioned_path = versions_dir / f"research_paper_{timestamp}.md"
    versioned_path.write_text(output_text, encoding="utf-8")
    print(f"📁 Versioned copy saved to: {versioned_path}")


if __name__ == "__main__":
    main()
