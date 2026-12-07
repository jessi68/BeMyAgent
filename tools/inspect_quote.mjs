import fs from "node:fs/promises";
import { FileBlob, SpreadsheetFile } from "@oai/artifact-tool";

const inputPath = "C:/Users/lynn3/Downloads/견적서.xlsx";
const outDir = "output/quote_inspection";
await fs.mkdir(outDir, { recursive: true });
const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(inputPath));

const summary = await workbook.inspect({
  kind: "workbook,sheet,table",
  maxChars: 5000,
  tableMaxRows: 8,
  tableMaxCols: 12,
  tableMaxCellChars: 80,
});
await fs.writeFile(`${outDir}/summary.json`, summary.ndjson ?? String(summary), "utf8");

const sheets = await workbook.inspect({ kind: "sheet", include: "id,name", maxChars: 3000 });
await fs.writeFile(`${outDir}/sheets.json`, sheets.ndjson ?? String(sheets), "utf8");

for (let i = 0; i < workbook.worksheets.items.length; i++) {
  const sheet = workbook.worksheets.getItemAt(i);
  const used = sheet.getUsedRange();
  const name = sheet.name;
  const safe = name.replace(/[^\p{L}\p{N}_-]/gu, "_");
  const region = await workbook.inspect({
    kind: "region,formula,computedStyle",
    sheetId: name,
    range: used ? used.address : "A1:L30",
    maxChars: 7000,
    options: { maxResults: 80 },
  });
  await fs.writeFile(`${outDir}/${safe}.json`, region.ndjson ?? String(region), "utf8");
  const preview = await workbook.render({ sheetName: name, autoCrop: "all", scale: 1, format: "png" });
  await fs.writeFile(`${outDir}/${safe}.png`, new Uint8Array(await preview.arrayBuffer()));
}
console.log(JSON.stringify({ outDir, sheetCount: workbook.worksheets.items.length }));
