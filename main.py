# main.py
import os
import shutil
from pathlib import Path

def main():
    # Resolve output directory
    output_dir = os.environ.get('MAKEFUN_OUTPUT_DIR', '/output')
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    # Resolve PREDICTED.json source location
    current_file_dir = Path(__file__).resolve().parent
    candidate_paths = [
        current_file_dir / 'PREDICTED.json',
        Path('/bot/PREDICTED.json'),
        Path('PREDICTED.json')
    ]

    src_path = None
    for p in candidate_paths:
        if p.is_file():
            src_path = p
            break

    if src_path is None:
        raise FileNotFoundError('PREDICTED.json not found in expected locations.')

    dest_path = out_path / 'PREDICTED.json'

    # Copy file byte-identical
    shutil.copyfile(src_path, dest_path)

    # Print one summary line
    print(f'Successfully copied {src_path} to {dest_path}')

if __name__ == '__main__':
    main()
