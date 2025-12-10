"""CLI entrypoint for auto-ops-agent."""

import argparse
import json
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

from auto_ops_agent.config.policy_loader import load_policy
from auto_ops_agent.config.input_loader import load_input
from auto_ops_agent.engine.policy_engine import PolicyEngine
from auto_ops_agent.execution.executor import build_output
from auto_ops_agent.logging_utils.audit_logger import AuditLogger
from auto_ops_agent.parsing import IntentParser, GeminiLLMClient

# Load environment variables from .env file
load_dotenv()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments.
    
    Args:
        argv: Command-line arguments. If None, uses sys.argv.
        
    Returns:
        Parsed arguments namespace.
    """
    parser = argparse.ArgumentParser(
        prog="auto-ops-agent",
        description="Policy-driven operations request processor",
    )

    parser.add_argument(
        "input_file",
        type=Path,
        help="Path to input requests file (JSON)",
    )
    parser.add_argument(
        "--policy",
        type=Path,
        default=Path("data/config/policy.json"),
        help="Path to policy.json configuration file (default: data/config/policy.json)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to output file (default: stdout)",
    )
    parser.add_argument(
        "--log",
        type=Path,
        default=None,
        help="Path to audit log file (JSONL format)",
    )
    parser.add_argument(
        "--gemini-model",
        type=str,
        default="gemini-2.5-flash",
        help="Gemini model to use for LLM fallback (default: gemini-2.5-flash)",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Disable LLM fallback (regex-only mode)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress progress output",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose logging output (shows DEBUG/INFO messages)",
    )

    return parser.parse_args(argv)


def print_table_header(quiet: bool = False):
    """Print the table header for processing results.
    
    Args:
        quiet: If True, suppress output.
    """
    if quiet:
        return
    
    print("", file=sys.stderr)
    print("┌" + "─" * 24 + "┬" + "─" * 22 + "┬" + "─" * 30 + "┐", file=sys.stderr)
    print(f"│ {'Request ID':<22} │ {'Parser':<20} │ {'Result':<28} │", file=sys.stderr)
    print("├" + "─" * 24 + "┼" + "─" * 22 + "┼" + "─" * 30 + "┤", file=sys.stderr)


def print_table_row(request_id: str, parser_info: str, result: str, quiet: bool = False):
    """Print a row in the processing table.
    
    Args:
        request_id: The request ID.
        parser_info: Which parser was used.
        result: The decision result.
        quiet: If True, suppress output.
    """
    if quiet:
        return
    
    # Truncate fields if too long
    req_id = request_id[:22] if len(request_id) > 22 else request_id
    parser = parser_info[:20] if len(parser_info) > 20 else parser_info
    res = result[:28] if len(result) > 28 else result
    
    print(f"│ {req_id:<22} │ {parser:<20} │ {res:<28} │", file=sys.stderr)


def print_table_footer(total: int, quiet: bool = False):
    """Print the table footer with summary.
    
    Args:
        total: Total number of requests processed.
        quiet: If True, suppress output.
    """
    if quiet:
        return
    
    print("└" + "─" * 24 + "┴" + "─" * 22 + "┴" + "─" * 30 + "┘", file=sys.stderr)
    print(f"✓ Processed {total} requests", file=sys.stderr)
    print("", file=sys.stderr)


def write_output(results: list[dict], output_path: Path | None) -> None:
    """Write results to output file or stdout.
    
    Args:
        results: List of result dictionaries to write.
        output_path: Path to output file, or None for stdout.
    """
    output_json = json.dumps(results, indent=2)

    if output_path is None:
        print(output_json)
    else:
        output_path.write_text(output_json)


def main(argv: list[str] | None = None) -> int:
    """Main entrypoint for the CLI.
    
    Args:
        argv: Command-line arguments. If None, uses sys.argv.
        
    Returns:
        Exit code (0 for success, non-zero for errors).
        
    Pipeline:
        1. Load policy configuration
        2. Load input requests
        3. Parse each request (regex first, LLM fallback if needed)
        4. Evaluate each intent against policy
        5. Convert decisions to output format
        6. Write output and audit log
    """
    args = parse_args(argv)

    # Configure logging if verbose mode is enabled
    if args.verbose:
        logging.basicConfig(
            level=logging.DEBUG,
            format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            datefmt="%H:%M:%S",
            stream=sys.stderr,
        )

    try:
        # Step 1: Load policy
        if not args.quiet:
            print("Loading policy and requests...", file=sys.stderr)
        policy_config = load_policy(args.policy)

        # Step 2: Load input requests
        raw_requests = load_input(args.input_file)
        total_requests = len(raw_requests)

        # Step 3: Initialize components
        # LLM client initialized for fallback (unless --no-llm)
        llm_client = None
        if not args.no_llm:
            # API key read from GEMINI_API_KEY env var (loaded from .env)
            llm_client = GeminiLLMClient(model=args.gemini_model)
            if not args.quiet:
                print(f"LLM fallback enabled: {args.gemini_model}", file=sys.stderr)
        else:
            if not args.quiet:
                print("Mode: Regex-only (LLM disabled)", file=sys.stderr)
        
        # Convert PolicyConfig to dict for parser (uses model_dump for Pydantic v2)
        policy_dict = policy_config.model_dump()
        parser = IntentParser(llm_client=llm_client, policy=policy_dict)
        engine = PolicyEngine(policy_config)
        logger = AuditLogger(args.log)

        # Print table header
        print_table_header(args.quiet)

        # Step 4: Process each request
        decisions = []
        for i, raw_request in enumerate(raw_requests, 1):
            # Parse intent
            intent = parser.parse(raw_request)
            
            # Build parser info string
            if intent.parser_source == "regex":
                if intent.fuzzy_corrections:
                    # Show fuzzy corrections were applied
                    corrections = [f"{orig}→{fixed}" for orig, fixed in intent.fuzzy_corrections[:2]]
                    if len(intent.fuzzy_corrections) > 2:
                        corrections.append("...")
                    parser_info = f"regex + fuzzy ({', '.join(corrections)})"
                else:
                    parser_info = "regex"
            else:
                # Both "llm" and "fallback" went through the LLM path
                parser_info = "llm"

            # Evaluate against policy
            decision = engine.evaluate(intent)
            decisions.append(decision)
            
            # Build result string
            status_emoji = {
                "APPROVED": "✓",
                "DENIED": "✗", 
                "REQUIRES_APPROVAL": "⏳",
                "CLARIFICATION_NEEDED": "?"
            }.get(decision.status.value, "•")
            
            result_parts = [f"{status_emoji} {decision.status.value}"]
            if decision.service:
                result_parts.append(f"({decision.service})")
            result = " ".join(result_parts)
            
            # Print row immediately as processed
            print_table_row(raw_request.id, parser_info, result, args.quiet)

            # Log for audit
            logger.log(intent, decision, parser_type=intent.parser_source)

        # Step 5: Build and write output
        print_table_footer(total_requests, args.quiet)
        results = build_output(decisions)
        write_output(results, args.output)

        return 0

    except FileNotFoundError as e:
        print(f"\nError: File not found - {e}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as e:
        print(f"\nError: Invalid JSON - {e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"\nError: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

