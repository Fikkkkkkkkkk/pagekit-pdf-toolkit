import { FileToolPage } from '../../shared/components/FileToolPage'

export function PowerPointToPdfPage() {
  return <FileToolPage title="PowerPoint to PDF" intro="Turn your slides into a PDF that opens anywhere." eyebrow="CONVERT YOUR DOCUMENTS" icon="slides"
    input="PowerPoint file" output="PDF" extension=".pptx" mime="application/vnd.openxmlformats-officedocument.presentationml.presentation" endpoint="/api/powerpoint-to-pdf" prepare
    wrongType="Choose a PowerPoint file with a .pptx extension. Save an older .ppt file as .pptx in PowerPoint first." action="Convert to PDF" every="Each slide becomes one page."
    hint="From slides to a PDF you can share" steps={[{ title: 'Choose your slides', detail: 'Up to 20 files, 25 MB each.' }, { title: 'Convert them', detail: 'Most files take a few seconds.' }, { title: 'Check, then download', detail: 'Look through the pages before you share them.' }]}
    side={{ title: 'Check it before you share', text: 'PageKit uses LibreOffice, not Microsoft PowerPoint, so text can sit a little differently and special effects can look simpler.', expect: 'Hidden slides and speaker notes are left out. Animations, sound, and video cannot play in a PDF: each slide shows everything on it at once. A font that the PageKit server does not have is replaced by a similar one.' }} />
}
