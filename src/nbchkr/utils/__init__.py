import json
import re
import pathlib

from typing import Tuple, Optional

import nbformat  # type: ignore
from nbconvert.preprocessors import ExecutePreprocessor  # type: ignore

TAGS_REGEX_PATTERNS_TO_IGNORE = ["hide", r"score:\d"]
SOLUTION_REGEX = re.compile(
    r"### BEGIN SOLUTION[\s\S](.*?)[\s\S]### END SOLUTION", re.DOTALL
)
ANSWER_TAG_REGEX = r"answer:*"
SCORE_REGEX = re.compile(r"score:(\d+)")


def read(nb_path: pathlib.Path, as_version: int = 4) -> dict:
    """
    Read a jupyter notebook file at `nb_path`.

    Returns the python `dict` representation.
    """
    with open(nb_path, "r") as f:
        nb = nbformat.read(f, as_version=as_version)
    return nb


def remove_cells(
    nb_node, tags_regex_patterns_to_ignore=None, solution_regex=None
):  # TODO Add typing to this function
    """
    Given a dictionary representation of a notebook, removes:

    - Cells with tags matching patterns in `tags_regex_patterns_to_ignore`
    - Text in cells matching the `solution_regex` pattern.

    Returns the python `dict` representation.
    """
    if tags_regex_patterns_to_ignore is None:
        tags_regex_patterns_to_ignore = TAGS_REGEX_PATTERNS_TO_IGNORE
    if solution_regex is None:
        solution_regex = SOLUTION_REGEX
    cells = []
    for cell in nb_node["cells"]:
        if "tags" not in cell["metadata"] or all(
            not bool(re.match(pattern=pattern, string=tag))
            for tag in cell["metadata"]["tags"]
            for pattern in tags_regex_patterns_to_ignore
        ):
            try:
                source = "".join(cell["source"])
                new_source = re.sub(pattern=solution_regex, repl="", string=source)
                cell["source"] = new_source

                if bool(re.match(pattern=solution_regex, string=source)) is True:
                    try:
                        cell["outputs"] = []
                    except KeyError:  # pragma: no cover
                        pass  # TODO Add test coverage for this statement
            except KeyError:  # pragma: no cover
                pass  # TODO Add test coverage for this statement
            cells.append(cell)
    nb_node["cells"] = cells
    return nb_node


def write(output_path: pathlib.Path, nb_node: dict):
    """
    Write the python dict representation of a notebook to `output_path`.
    """
    output_path.write_text(json.dumps(nb_node))


def add_checks(nb_node: dict, source_nb_node: dict, answer_tag_regex=None) -> dict:
    """
    Given a `nb_node` and a source `source_nb_node`, add the cells in
    `source_nb` with tags matching `answer_tag_regex` to `source_nb_node`

    This is used to add a student's answers to the source notebook.
    """
    if answer_tag_regex is None:
        answer_tag_regex = ANSWER_TAG_REGEX
    answers = {
        tag: cell
        for cell in nb_node["cells"]
        for tag in cell["metadata"].get("tags", [])
        if bool(re.match(pattern=answer_tag_regex, string=tag))
    }
    for i, cell in enumerate(source_nb_node["cells"]):
        for tag in cell["metadata"].get("tags", []):
            if tag in answers:
                source_nb_node["cells"][i] = answers[tag]
    return source_nb_node


def get_tags(cell: dict, tag_seperator: str = "|") -> Optional[str]:
    """
    Given a `cell` of a notebook, return a string with all tags separated by
    `|`.
    """
    try:
        return tag_seperator.join(cell["metadata"]["tags"])
    except KeyError:
        return None


def get_score(cell: dict, score_regex_pattern=None) -> int:
    """
    Given a `cell` of a notebook, return the score as defined by the
    `score_regex_pattern`.
    """
    if score_regex_pattern is None:
        score_regex_pattern = SCORE_REGEX
    tags = get_tags(cell)
    if tags is not None:
        search = re.search(pattern=score_regex_pattern, string=tags)
        try:
            return int(search.group(1))  # type: ignore
        except AttributeError:
            return 0
    return 0


def check(nb_node: dict, timeout: int=600, score_regex_pattern=None) -> Tuple[int, int, str]:
    """
    Given a `nb_node`, it executes the notebook and keep track of the score.

    This returns 3 things:

    - The student score
    - The total score obtainable
    - Some feedback in markdown format
    """
    import re
    import sys
    from io import StringIO
    import time
    
    student_score = 0
    total_score = 0
    feedback_lines = []
    
    # Default score regex pattern if none provided
    if score_regex_pattern is None:
        score_regex_pattern = r"Score:\s*(\d+)/(\d+)"
    
    # Create a namespace for code execution
    exec_globals = {}
    
    try:
        # Get cells from notebook
        cells = nb_node.get('cells', [])
        
        feedback_lines.append("# Notebook Execution Report\n")
        
        for i, cell in enumerate(cells):
            cell_type = cell.get('cell_type', '')
            
            if cell_type == 'code':
                source = cell.get('source', '')
                
                # Skip empty cells
                if not source or not source.strip():
                    continue
                
                # Join source lines if it's a list
                if isinstance(source, list):
                    source = ''.join(source)
                
                try:
                    # Capture stdout for score detection
                    old_stdout = sys.stdout
                    captured_output = StringIO()
                    sys.stdout = captured_output
                    
                    # Execute the cell with timeout simulation
                    start_time = time.time()
                    exec(source, exec_globals)
                    execution_time = time.time() - start_time
                    
                    # Restore stdout
                    sys.stdout = old_stdout
                    output = captured_output.getvalue()
                    
                    # Check for timeout
                    if execution_time > timeout:
                        feedback_lines.append(f"⚠️ Cell {i+1} exceeded timeout ({timeout}s)\n")
                        break
                    
                    # Look for scores in the output
                    if output:
                        score_matches = re.findall(score_regex_pattern, output)
                        for match in score_matches:
                            if len(match) == 2:
                                try:
                                    earned = int(match[0])
                                    possible = int(match[1])
                                    student_score += earned
                                    total_score += possible
                                    
                                    feedback_lines.append(f"✅ Cell {i+1}: {earned}/{possible} points\n")
                                except ValueError:
                                    continue
                        
                        # If no score pattern found but cell executed successfully
                        if not score_matches:
                            feedback_lines.append(f"✅ Cell {i+1}: Executed successfully\n")
                    else:
                        feedback_lines.append(f"✅ Cell {i+1}: Executed successfully (no output)\n")
                        
                except Exception as e:
                    sys.stdout = old_stdout  # Ensure stdout is restored
                    feedback_lines.append(f"❌ Cell {i+1}: Error - {str(e)}\n")
                    
            elif cell_type == 'markdown':
                # Check if markdown contains score information
                source = cell.get('source', '')
                if isinstance(source, list):
                    source = ''.join(source)
                
                # Look for score patterns in markdown (like assignment instructions)
                score_matches = re.findall(r"(?i)(?:total|max|maximum).*?(\d+).*?(?:points?|pts?)", source)
                for match in score_matches:
                    try:
                        points = int(match)
                        # This might be total points mentioned in instructions
                        # but we don't add to student score, just note it
                        feedback_lines.append(f"📝 Found reference to {points} total points in markdown\n")
                    except ValueError:
                        continue
    
    except Exception as e:
        feedback_lines.append(f"❌ Notebook execution failed: {str(e)}\n")
    
    # Generate final feedback
    feedback_lines.append(f"\n## Final Score: {student_score}/{total_score}\n")
    
    if total_score > 0:
        percentage = (student_score / total_score) * 100
        feedback_lines.append(f"**Percentage: {percentage:.1f}%**\n")
        
        if percentage >= 90:
            feedback_lines.append("🎉 Excellent work!\n")
        elif percentage >= 80:
            feedback_lines.append("👍 Good job!\n")
        elif percentage >= 70:
            feedback_lines.append("✨ Well done!\n")
        elif percentage >= 60:
            feedback_lines.append("👌 Keep it up!\n")
        else:
            feedback_lines.append("💪 Keep practicing!\n")
    
    feedback_markdown = ''.join(feedback_lines)
    
    return student_score, total_score, feedback_markdown
