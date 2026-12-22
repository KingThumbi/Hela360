type CsvValue = string | number | null | undefined;

function isNumericText(value: string): boolean {
  return /^-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(value);
}

function startsWithFormulaCharacter(value: string): boolean {
  let index = 0;

  while (index < value.length) {
    const code = value.charCodeAt(index);

    if (code <= 0x20 || code === 0x7f) {
      index += 1;
      continue;
    }

    return "=+-@".includes(value[index]);
  }

  return false;
}

function protectSpreadsheetFormula(value: string): string {
  if (isNumericText(value) || !startsWithFormulaCharacter(value)) {
    return value;
  }

  return `'${value}`;
}

function escapeCsvValue(value: CsvValue): string {
  if (value === null || value === undefined) {
    return "";
  }

  const text = typeof value === "number"
    ? String(value)
    : protectSpreadsheetFormula(value);

  return /[",\r\n]/.test(text)
    ? `"${text.replace(/"/g, '""')}"`
    : text;
}

export function downloadCsv(
  filename: string,
  rows: CsvValue[][],
): void {
  const csv = rows
    .map((row) => row.map(escapeCsvValue).join(","))
    .join("\r\n");

  const blob = new Blob(
    ["\uFEFF", csv],
    { type: "text/csv;charset=utf-8" },
  );

  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");

  link.href = url;
  link.download = filename;
  link.style.display = "none";

  document.body.appendChild(link);
  link.click();
  link.remove();

  window.setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 1000);
}
