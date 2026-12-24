"""Portable builds install through SAV Imports' verified shared registry only."""
ERROR=("Standalone vehicle installers are unavailable in the portable build. "
       "Use in-app Install vehicle with a compatible runner and its existing VISE installation.")
def make(*args,**kwargs):
    raise ValueError(ERROR)
if __name__=="__main__":raise SystemExit(ERROR)
