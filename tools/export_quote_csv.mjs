import fs from "node:fs/promises";
import { FileBlob, SpreadsheetFile } from "@oai/artifact-tool";

const inputPath = "output/quote_example/견적서_예시_완성본.xlsx";
const outputPath = "output/quote_example/견적서_예시_완성본.csv";
const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(inputPath));
const sheet = workbook.worksheets.getItem("시트 1");
const values = sheet.getRange("A1:G25").values;

const csvCell = (value) => {
  if (value === null || value === undefined) return "";
  const text = value instanceof Date ? value.toISOString().slice(0, 10) : String(value);
  return /[",\n\r]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
};
const csv = "\uFEFF" + values.map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
await fs.writeFile(outputPath, csv, "utf8");
console.log(JSON.stringify({ outputPath, rows: values.length, columns: values[0].length }));
