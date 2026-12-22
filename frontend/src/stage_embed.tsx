import React from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { StageEmbedController, type StageEmbedHandle } from './StageEmbedApp';
import type { ProjectData } from './types';

interface UpdatePayload {
  project: ProjectData | null;
  mode: 'code3d' | 'hybrid';
  timeSec: number;
}

declare global {
  interface Window {
    LCSStageEmbed?: {
      mount: (container: HTMLElement) => void;
      update: (payload: UpdatePayload) => void;
    };
  }
}

let mountedRoot: Root | null = null;
let mountedContainer: HTMLElement | null = null;
let apiHandle: StageEmbedHandle | null = null;
let pendingPayload: UpdatePayload | null = null;

function mount(container: HTMLElement): void {
  if (!container) return;
  if (mountedContainer === container && mountedRoot) return;
  mountedContainer = container;
  mountedRoot = createRoot(container);
  mountedRoot.render(
    <StageEmbedController
      register={(api) => {
        apiHandle = api;
        if (pendingPayload) {
          const p = pendingPayload;
          pendingPayload = null;
          api.update(p);
        }
      }}
    />,
  );
}

function update(payload: UpdatePayload): void {
  if (apiHandle) {
    apiHandle.update(payload);
  } else {
    pendingPayload = payload;
  }
}

window.LCSStageEmbed = { mount, update };
