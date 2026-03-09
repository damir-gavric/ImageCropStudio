# Image Crop Studio

Desktop app for batch image cropping with an interactive preview, adjustable crop handles, export format selection, and gallery list/grid views.

Load a folder with images, define the crop once, apply the same crop to all images, and save the results automatically into a new `cropped` folder.

![Image Crop Studio screenshot](docs/img.png)

## Features

- Interactive crop selection with drag, resize handles, and live preview
- Relative or absolute crop mode
- Batch export for `Keep original`, `PNG`, or `JPEG`
- JPEG quality control when relevant
- Gallery sidebar with `list` and `grid` view modes
- White modern PySide6-based interface

## Requirements

- Python 3.13+
- `PySide6`
- `Pillow`
- Optional: `PyQt-Fluent-Widgets`

## Run

From the project root:

```powershell
cmd /c ".venv\Scripts\python.exe main.py"
```

If you are not using the existing virtual environment, install the dependencies first:

```powershell
pip install PySide6 Pillow PyQt-Fluent-Widgets
```

## Project Structure

- `main.py`: application entry point and GUI implementation
- `docs/img.png`: screenshot used in this README

## Build Command

.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name ImageCropStudio --icon docs\icon.ico --add-data="docs\icon.ico:docs" main.py

## License

MIT. See `LICENSE`.
