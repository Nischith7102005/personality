import { useRef, useState } from 'react';
import type { DragEvent } from 'react';
import { AlertTriangle, Check, FileAudio, FileText, Image as ImageIcon, Loader2, Trash2, Upload, Video, X } from 'lucide-react';
import { uploadAsset, type UploadResult } from '../api';
import type { Asset } from '../types';
import { Chip, formatBytes } from './common';

const KIND_ICON = {
  image: ImageIcon,
  audio: FileAudio,
  video: Video,
  document: FileText,
  avatar_model: Upload,
} as const;

interface UploadDropProps {
  personId: string;
  accept: string;
  label: string;
  hint: string;
  assets: Asset[];
  onUploaded: (result: UploadResult) => void;
  onDelete?: (assetId: string) => void;
  showAnalysis?: boolean;
  multiple?: boolean;
  compact?: boolean;
}

interface PendingUpload {
  id: string;
  name: string;
  progress: number;
  error?: string;
}

export default function UploadDrop({
  personId,
  accept,
  label,
  hint,
  assets,
  onUploaded,
  onDelete,
  showAnalysis = false,
  multiple = true,
  compact = false,
}: UploadDropProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [pending, setPending] = useState<PendingUpload[]>([]);
  const [error, setError] = useState<string | null>(null);

  const send = async (files: FileList | File[]) => {
    setError(null);
    const list = Array.from(files).slice(0, multiple ? 24 : 1);
    for (const file of list) {
      const id = `${file.name}-${file.size}-${Math.random().toString(36).slice(2, 6)}`;
      setPending((current) => [...current, { id, name: file.name, progress: 0 }]);
      try {
        const result = await uploadAsset(personId, file, (progress) => {
          setPending((current) => current.map((item) => (item.id === id ? { ...item, progress } : item)));
        });
        onUploaded(result);
        setPending((current) => current.filter((item) => item.id !== id));
      } catch (err) {
        const message = err instanceof Error ? err.message : 'Upload failed';
        setPending((current) => current.map((item) => (item.id === id ? { ...item, error: message } : item)));
        setError(message);
      }
    }
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    if (event.dataTransfer.files?.length) void send(event.dataTransfer.files);
  };

  return (
    <div className={`upload ${compact ? 'upload-compact' : ''}`}>
      <div
        className={`dropzone ${dragging ? 'dropzone-active' : ''}`}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        onClick={() => inputRef.current?.click()}
        role="button"
        tabIndex={0}
        onKeyDown={(event) => {
          if (event.key === 'Enter' || event.key === ' ') inputRef.current?.click();
        }}
      >
        <Upload size={20} />
        <div>
          <strong>{label}</strong>
          <p>{hint}</p>
        </div>
        <span className="dropzone-button">Browse files</span>
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          multiple={multiple}
          hidden
          onChange={(event) => {
            if (event.target.files?.length) void send(event.target.files);
            event.target.value = '';
          }}
        />
      </div>

      {pending.length > 0 && (
        <ul className="upload-list">
          {pending.map((item) => (
            <li key={item.id} className="upload-item">
              <Loader2 size={15} className="spin" />
              <span className="upload-name">{item.name}</span>
              <div className="upload-bar">
                <div style={{ width: `${Math.round(item.progress * 100)}%` }} />
              </div>
              {item.error ? <Chip tone="bad">{item.error.slice(0, 60)}</Chip> : null}
            </li>
          ))}
        </ul>
      )}

      {error && !pending.some((item) => item.error) && (
        <p className="inline-error">
          <AlertTriangle size={14} /> {error}
        </p>
      )}

      {assets.length > 0 && (
        <ul className="asset-list">
          {assets.map((asset) => {
            const Icon = KIND_ICON[asset.kind] ?? FileText;
            return (
              <li key={asset.id} className="asset-item">
                <span className="asset-icon">
                  {asset.analysis?.cropUrl ? (
                    <img src={asset.analysis.cropUrl} alt="" />
                  ) : (
                    <Icon size={16} />
                  )}
                </span>
                <div className="asset-meta">
                  <span className="asset-name">{asset.filename}</span>
                  <span className="asset-detail">
                    {formatBytes(asset.size)} · {asset.kind}
                    {asset.audio?.duration ? ` · ${Math.round(asset.audio.duration)}s` : ''}
                    {asset.audio?.f0Median ? ` · ${Math.round(asset.audio.f0Median)} Hz` : ''}
                  </span>
                  {showAnalysis && asset.analysis?.faceFound !== undefined && (
                    <span className="asset-swatches">
                      {asset.analysis.faceFound ? (
                        <>
                          <Chip tone="good">face found</Chip>
                          {asset.analysis.skinHex && (
                            <i className="swatch" style={{ background: asset.analysis.skinHex }} title={`skin ${asset.analysis.skinHex}`} />
                          )}
                          {asset.analysis.hairHex && (
                            <i className="swatch" style={{ background: asset.analysis.hairHex }} title={`hair ${asset.analysis.hairHex}`} />
                          )}
                        </>
                      ) : (
                        <Chip tone="warn">no face detected</Chip>
                      )}
                    </span>
                  )}
                  {asset.warnings?.length ? (
                    <span className="asset-warning" title={asset.warnings.join(' · ')}>
                      <AlertTriangle size={12} /> {asset.warnings[0]}
                    </span>
                  ) : null}
                </div>
                <span className={`asset-status asset-${asset.status}`}>
                  {asset.status === 'processed' ? <Check size={14} /> : asset.status === 'error' ? <X size={14} /> : null}
                </span>
                {onDelete && (
                  <button
                    type="button"
                    className="icon-btn subtle"
                    onClick={() => onDelete(asset.id)}
                    aria-label={`Remove ${asset.filename}`}
                    title="Remove this upload and reprocess"
                  >
                    <Trash2 size={14} />
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
