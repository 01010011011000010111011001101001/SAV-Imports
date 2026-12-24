"""Filename rules shared by local asset URIs and source packages."""
import re


def safe_member_segment(part):
    return not (not part or part.endswith((" ", ".")) or len(part) > 255
                or re.search(r'[\\:*?"<>|\x00-\x1f]', part)
                or re.fullmatch(r'(?i:con|prn|aux|nul|(?:com|lpt)[0-9¹²³])', part.split(".")[0].rstrip()))
