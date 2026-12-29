/* The phone's camera as a barcode reader, where the browser has one (Chrome on Android). Every new code is added once, with a buzz. */
import { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { Button } from '../ui/button';

export const canScan = () => typeof window !== 'undefined' && 'BarcodeDetector' in window && !!navigator.mediaDevices?.getUserMedia;

export default function Scanner({ onCode, onClose }) {
  const video = useRef(null), last = useRef({ code: '', at: 0 }), send = useRef(onCode);
  const [wrong, setWrong] = useState('');
  send.current = onCode;
  useEffect(() => {
    let stream, timer, off = false;
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1920 } } });
        if (off) { stream.getTracks().forEach((t) => t.stop()); return; }
        video.current.srcObject = stream; await video.current.play();
        const reader = new window.BarcodeDetector();
        const look = async () => {
          if (off) return;
          try {
            for (const c of await reader.detect(video.current)) {
              const code = c.rawValue.trim(), now = Date.now();
              if (code && (code !== last.current.code || now - last.current.at > 2500)) { last.current = { code, at: now }; if (send.current(code)) navigator.vibrate?.(60); }
            }
          } catch { /* a frame that wasn't ready */ }
          timer = setTimeout(look, 220);
        };
        look();
      } catch { setWrong('The camera can’t be used. Allow it in the browser’s settings, or type the number.'); }
    })();
    return () => { off = true; clearTimeout(timer); stream?.getTracks().forEach((t) => t.stop()); };
  }, []);
  return (
    <div className="relative overflow-hidden rounded-lg bg-slate-900" data-testid="scanner">
      {wrong ? <p className="p-4 text-sm text-white">{wrong}</p> : <><video ref={video} muted playsInline className="h-52 w-full object-cover" /><div className="pointer-events-none absolute inset-x-8 top-1/2 h-0.5 bg-rose-500/80" /></>}
      <Button type="button" size="icon" variant="outline" className="absolute right-2 top-2 h-9 w-9" onClick={onClose} aria-label="Stop scanning"><X className="h-4 w-4" /></Button>
    </div>
  );
}
