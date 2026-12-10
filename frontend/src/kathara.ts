// Reading a Katharà lab folder picked with <input webkitdirectory>. Only the
// top-level lab.conf and *.startup files are read; every other file is listed by
// name only (the server uses <node>/etc/frr/ to recognise routers).

export interface KatharaFolder {
  folder: string;
  files: Record<string, string>;
  paths: string[];
}

export async function readKatharaFolder(list: FileList): Promise<KatharaFolder> {
  const picked = Array.from(list);
  const folder = picked[0]?.webkitRelativePath.split("/")[0] || "lab";
  const files: Record<string, string> = {};
  const paths: string[] = [];
  const reads: Promise<void>[] = [];
  for (const file of picked) {
    const path = file.webkitRelativePath.split("/").slice(1).join("/");
    if (!path) continue;
    paths.push(path);
    if (!path.includes("/") && (path === "lab.conf" || path.endsWith(".startup"))) {
      reads.push(file.text().then((text) => void (files[path] = text)));
    }
  }
  if (!paths.includes("lab.conf")) {
    throw new Error(`No lab.conf at the top of ${folder}: pick the folder that contains lab.conf.`);
  }
  await Promise.all(reads);
  return { folder, files, paths };
}
