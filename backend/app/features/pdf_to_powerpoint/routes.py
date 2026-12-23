"""PDF to PowerPoint HTTP endpoint."""

from ...shared.pdf_tool import pdf_tool_blueprint
from .processing import convert_to_powerpoint

pdf_to_powerpoint_blueprint = pdf_tool_blueprint("pdf-to-powerpoint", lambda source, _form, progress: convert_to_powerpoint(source, progress), "PageKit-converted-{}.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation")
