"use client";

import React, { useEffect, useRef } from "react";

interface ScoreRadarProps {
  scores: { label: string; value: number; max?: number }[];
  size?: number;
}

export default function ScoreRadar({ scores, size = 280 }: ScoreRadarProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    canvas.width = size * dpr;
    canvas.height = size * dpr;
    canvas.style.width = `${size}px`;
    canvas.style.height = `${size}px`;
    ctx.scale(dpr, dpr);

    const center = size / 2;
    const radius = size / 2 - 40;
    const maxVal = 100;
    const levels = 5;
    const count = scores.length;

    // Clear
    ctx.clearRect(0, 0, size, size);

    // Draw grid
    for (let level = 1; level <= levels; level++) {
      const r = (radius * level) / levels;
      ctx.beginPath();
      for (let i = 0; i <= count; i++) {
        const angle = (Math.PI * 2 * i) / count - Math.PI / 2;
        const x = center + r * Math.cos(angle);
        const y = center + r * Math.sin(angle);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.strokeStyle = level === levels ? "#cbd5e1" : "#e2e8f0";
      ctx.lineWidth = level === levels ? 1.5 : 0.5;
      ctx.stroke();

      // Grid labels
      if (level < levels) {
        ctx.fillStyle = "#94a3b8";
        ctx.font = "10px -apple-system, sans-serif";
        ctx.textAlign = "left";
        ctx.fillText(`${Math.round((maxVal * level) / levels)}`, center + 3, center - r + 4);
      }
    }

    // Draw axes
    for (let i = 0; i < count; i++) {
      const angle = (Math.PI * 2 * i) / count - Math.PI / 2;
      ctx.beginPath();
      ctx.moveTo(center, center);
      ctx.lineTo(center + radius * Math.cos(angle), center + radius * Math.sin(angle));
      ctx.strokeStyle = "#e2e8f0";
      ctx.lineWidth = 0.5;
      ctx.stroke();
    }

    // Draw data polygon
    ctx.beginPath();
    for (let i = 0; i <= count; i++) {
      const idx = i % count;
      const s = scores[idx];
      const angle = (Math.PI * 2 * idx) / count - Math.PI / 2;
      const val = Math.max(0.03, s.value / maxVal);
      const x = center + radius * val * Math.cos(angle);
      const y = center + radius * val * Math.sin(angle);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.closePath();

    // Gradient fill
    const gradient = ctx.createRadialGradient(center, center, 0, center, center, radius);
    gradient.addColorStop(0, "rgba(37, 99, 235, 0.25)");
    gradient.addColorStop(1, "rgba(37, 99, 235, 0.05)");
    ctx.fillStyle = gradient;
    ctx.fill();

    ctx.strokeStyle = "#2563EB";
    ctx.lineWidth = 2;
    ctx.stroke();

    // Draw dots
    for (let i = 0; i < count; i++) {
      const s = scores[i];
      const angle = (Math.PI * 2 * i) / count - Math.PI / 2;
      const val = Math.max(0.03, s.value / maxVal);
      const x = center + radius * val * Math.cos(angle);
      const y = center + radius * val * Math.sin(angle);

      ctx.beginPath();
      ctx.arc(x, y, 4, 0, Math.PI * 2);
      ctx.fillStyle = "#2563EB";
      ctx.fill();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 2;
      ctx.stroke();

      // Value label near dot
      ctx.fillStyle = "#1e40af";
      ctx.font = "bold 11px -apple-system, sans-serif";
      ctx.textAlign = "center";
      const labelX = x + (x - center) * 0.15;
      const labelY = y + (y - center) * 0.15;
      ctx.fillText(`${s.value}`, labelX, labelY - 4);
    }

    // Draw labels
    for (let i = 0; i < count; i++) {
      const s = scores[i];
      const angle = (Math.PI * 2 * i) / count - Math.PI / 2;
      const labelR = radius + 22;
      const x = center + labelR * Math.cos(angle);
      const y = center + labelR * Math.sin(angle);

      ctx.fillStyle = "#475569";
      ctx.font = "12px -apple-system, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(s.label, x, y);
    }
  }, [scores, size]);

  return (
    <div className="flex justify-center">
      <canvas ref={canvasRef} className="max-w-full" />
    </div>
  );
}