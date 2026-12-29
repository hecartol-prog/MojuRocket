"use client";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useRef, useState, type DragEvent } from "react";

export function RfqFilePicker({
  accept,
  disabled,
  onFiles,
  chooseLabel,
  dropLabel,
  browseAllLabel,
}: {
  accept: string;
  disabled?: boolean;
  onFiles: (files: File[]) => void;
  chooseLabel: string;
  dropLabel: string;
  browseAllLabel: string;
}) {
  const cadInput = useRef<HTMLInputElement>(null);
  const allInput = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);

  function take(list: FileList | null) {
    const files = Array.from(list || []);
    if (files.length) onFiles(files);
  }

  function onDragOver(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    setDragOver(true);
  }

  return (
    <div
      data-testid="rfq-file-dropzone"
      onDragOver={onDragOver}
      onDragEnter={onDragOver}
      onDragLeave={() => setDragOver(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragOver(false);
        take(event.dataTransfer.files);
      }}
      className={cn(
        "rounded-lg border border-dashed p-4",
        dragOver ? "border-orange-500 bg-orange-950/40" : "border-slate-700 bg-slate-950/40",
      )}
    >
      <input
        ref={cadInput}
        className="sr-only"
        type="file"
        multiple
        accept={accept}
        data-testid="rfq-wizard-file-input"
        disabled={disabled}
        onChange={(event) => {
          take(event.target.files);
          event.target.value = "";
        }}
      />
      <input
        ref={allInput}
        className="sr-only"
        type="file"
        multiple
        data-testid="rfq-wizard-file-input-all"
        disabled={disabled}
        onChange={(event) => {
          take(event.target.files);
          event.target.value = "";
        }}
      />
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" onClick={() => cadInput.current?.click()} disabled={disabled}>
          {chooseLabel}
        </Button>
        <button
          type="button"
          className="text-xs text-orange-300 underline-offset-2 hover:underline"
          onClick={() => allInput.current?.click()}
          disabled={disabled}
          data-testid="rfq-browse-all-files"
        >
          {browseAllLabel}
        </button>
      </div>
      <p className="mt-2 text-xs text-slate-500">{dropLabel}</p>
    </div>
  );
}
