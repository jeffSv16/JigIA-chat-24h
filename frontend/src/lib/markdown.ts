function escapeHtml(value: string): string {
	return value
		.replace(/&/g, '&amp;')
		.replace(/</g, '&lt;')
		.replace(/>/g, '&gt;')
		.replace(/"/g, '&quot;');
}

function inline(value: string): string {
	return value
		.replace(/`([^`]+)`/g, '<code>$1</code>')
		.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
		.replace(/(^|[^\*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
}

function isRuleRow(line: string): boolean {
	const cells = line
		.trim()
		.replace(/^\|/, '')
		.replace(/\|$/, '')
		.split('|');
	return cells.length > 1 && cells.every((cell) => /^\s*:?-{3,}:?\s*$/.test(cell));
}

function pipeCells(line: string): string[] | null {
	const trimmed = line.trim();
	if (!trimmed.includes('|') || isRuleRow(trimmed)) return null;
	const body = trimmed.replace(/^\|/, '').replace(/\|$/, '');
	const cells = body.split('|').map((cell) => cell.trim());
	return cells.length >= 2 ? cells : null;
}

function gapCells(line: string): string[] | null {
	const parts = line
		.trim()
		.split(/\t+|\s{2,}/)
		.map((part) => part.trim())
		.filter((part) => part.length > 0);
	return parts.length >= 2 ? parts : null;
}

function table(rows: string[][]): string {
	const [head, ...body] = rows;
	const header = head.map((cell) => `<th>${inline(cell)}</th>`).join('');
	const lines = body
		.map((row) => `<tr>${row.map((cell) => `<td>${inline(cell)}</td>`).join('')}</tr>`)
		.join('');
	return `<table><thead><tr>${header}</tr></thead><tbody>${lines}</tbody></table>`;
}

function block(paragraph: string): string {
	const lines = paragraph.split('\n').filter((line) => line.trim().length > 0);
	if (lines.length === 0) return '';

	const listPattern = /^(\s*[-*]|\s*\d+\.)\s+/;
	if (lines.every((line) => listPattern.test(line))) {
		const items = lines.map((line) => `<li>${inline(line.replace(listPattern, ''))}</li>`).join('');
		const ordered = lines.every((line) => /^\s*\d+\./.test(line));
		return ordered ? `<ol>${items}</ol>` : `<ul>${items}</ul>`;
	}

	const pipeRows = lines.filter((line) => !isRuleRow(line)).map(pipeCells);
	if (lines.some((line) => line.includes('|')) && pipeRows.every((row) => row !== null)) {
		return table(pipeRows as string[][]);
	}

	const gapRows = lines.map(gapCells);
	if (lines.length >= 2 && gapRows.every((row) => row !== null)) {
		return table(gapRows as string[][]);
	}

	return `<p>${inline(lines.join('<br />'))}</p>`;
}

function textBlocks(chunk: string): string {
	return chunk
		.split(/\n{2,}/)
		.map((paragraph) => block(paragraph))
		.filter((html) => html.length > 0)
		.join('');
}

export function renderMarkdown(source: string): string {
	const escaped = escapeHtml(source).replace(/\r\n/g, '\n');
	const chunks = escaped.split('```');
	return chunks
		.map((chunk, index) => {
			if (index % 2 === 1) {
				const code = chunk.replace(/^[a-zA-Z0-9]+\n/, '').replace(/\n$/, '');
				return `<pre><code>${code}</code></pre>`;
			}
			return textBlocks(chunk);
		})
		.join('');
}
