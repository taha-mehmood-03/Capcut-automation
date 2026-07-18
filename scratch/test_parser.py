import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from core.parser import parse_input_file
import pprint

ch, im, meta = parse_input_file("e:/Capcut Automation/templates/_uploaded_input.txt")
print("METADATA:")
pprint.pprint(meta)
print("\nCHAPTERS:")
pprint.pprint(ch)
