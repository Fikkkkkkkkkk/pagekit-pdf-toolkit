# Shared backend code

Add utilities here only when multiple implemented features need them.

- `progress.py`: the progress reporter used by every available tool. It provides the progress blueprint, per-request progress records that expire after 15 minutes, and the `ProgressCancelled` signal that stops processing when the client cancels.
- `storage.py`: private temporary folders for the tools that turn one upload into one download.
- `pdf_tool.py`: the endpoint of a tool that turns one PDF into one download. The tool only gives its work and the name of the result.
- `office/`: Word, PowerPoint, and Excel to PDF: the endpoints, upload checks, and the LibreOffice program.
