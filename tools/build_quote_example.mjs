import fs from "node:fs/promises";
import { FileBlob, SpreadsheetFile } from "@oai/artifact-tool";

const inputPath = "C:/Users/lynn3/Downloads/견적서.xlsx";
const outputDir = "output/quote_example";
const outputPath = `${outputDir}/견적서_예시_완성본.xlsx`;
await fs.mkdir(outputDir, { recursive: true });
const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(inputPath));
const sheet = workbook.worksheets.getItem("시트 1");

// Preserve the source layout while preventing amount values from wrapping vertically.
sheet.getRange("E1:E25").format.columnWidth = 14;
sheet.getRange("F1:F25").format.columnWidth = 8;
sheet.getRange("G1:G25").format.columnWidth = 16;

// Block writes keep the template's layout/formulas intact and minimize tool payload.
sheet.getRange("D5:E5").values = [[new Date("2026-12-05T00:00:00"), "클라이언트 명"]];
sheet.getRange("A12:B16").values = [
  ["콘텐츠 디자인", "카드뉴스 디자인"],
  [null, "- 1080*1080"],
  [null, "- 표지 포함 견적"],
  [null, "- 일러스트 카드뉴스"],
  ["추가 작업", "수정 1회 포함"],
];
sheet.getRange("E12:F16").values = [
  [150000, 1],
  [30000, 2],
  [20000, 1],
  [50000, 1],
  [10000, 1],
];
sheet.getRange("A22:G22").values = [["비고", "계약 기준에 따라 무료 수정 1회 포함", null, null, null, null, null]];

const xlsx = await SpreadsheetFile.exportXlsx(workbook);
await xlsx.save(outputPath);
const preview = await workbook.render({ sheetName: "시트 1", range: "A1:G22", scale: 2, format: "png" });
await fs.writeFile(`${outputDir}/견적서_예시_미리보기.png`, new Uint8Array(await preview.arrayBuffer()));
console.log(JSON.stringify({ outputPath, previewPath: `${outputDir}/견적서_예시_미리보기.png` }));
