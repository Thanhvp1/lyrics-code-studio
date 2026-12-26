import React, { useMemo, useRef } from 'react';
import { Player, type PlayerRef } from '@remotion/player';
import { MacroCodeLyrics } from './remotion/MacroCodeLyrics';
import type { CompositionProps, ProjectData, VisualModeId } from './types';

export interface StageEmbedProps {
  project: ProjectData | null;
  mode: VisualModeId;
  timeSec: number;
  playerRef: React.RefObject<PlayerRef | null>;
}

export const StageEmbedApp: React.FC<StageEmbedProps> = ({ project, mode, playerRef }) => {
  const fps = Math.max(1, project?.meta?.fps || 60);
  const width = Math.max(64, project?.meta?.width || 1080);
  const height = Math.max(64, project?.meta?.height || 1920);
  const durationInFrames = Math.max(30, Math.ceil(((project?.meta?.durationMs || 12000) / 1000) * fps));

  const inputProps = useMemo<CompositionProps | null>(() => {
    if (!project) return null;
    return {
      project,
      audioUrl: null,
      includeAudio: false,
      startOffsetMs: 0,
      transparentBg: mode === 'hybrid',
      visualMode: mode === 'hybrid' ? 'code3d' : mode,
      jizuraProject: null,
      backdropUrl: project.meta?.backdropUrl || null,
    };
  }, [project, mode]);

  if (!project || !inputProps) {
    return null;
  }

  return (
    <div
      style={{
        position: 'relative',
        width: '100%',
        height: '100%',
        background: 'transparent',
        pointerEvents: 'none',
        overflow: 'hidden',
      }}
    >
      <Player
        ref={playerRef}
        component={MacroCodeLyrics as unknown as React.FC<Record<string, unknown>>}
        inputProps={inputProps}
        durationInFrames={durationInFrames}
        fps={fps}
        compositionWidth={width}
        compositionHeight={height}
        controls={false}
        clickToPlay={false}
        loop={false}
        showVolumeControls={false}
        acknowledgeRemotionLicense
        style={{
          width: '100%',
          height: '100%',
          backgroundColor: 'transparent',
        }}
      />
    </div>
  );
};

export interface StageEmbedHandle {
  update: (payload: { project: ProjectData | null; mode: 'code3d' | 'hybrid'; timeSec: number }) => void;
}

export const StageEmbedController: React.FC<{
  register: (api: StageEmbedHandle) => void;
}> = ({ register }) => {
  const playerRef = useRef<PlayerRef | null>(null);
  const [state, setState] = React.useState<{ project: ProjectData | null; mode: 'code3d' | 'hybrid' }>({
    project: null,
    mode: 'code3d',
  });
  const stateRef = useRef(state);
  const lastFrameRef = useRef<number>(-1);
  stateRef.current = state;

  React.useEffect(() => {
    register({
      update: ({ project, mode, timeSec }) => {
        const prev = stateRef.current;
        const projectChanged = prev.project !== project || prev.mode !== mode;
        if (projectChanged) {
          stateRef.current = { project, mode };
          lastFrameRef.current = -1;
          setState({ project, mode });
        }
        if (project && playerRef.current) {
          const fps = Math.max(1, project.meta?.fps || 60);
          const durationInFrames = Math.max(30, Math.ceil(((project.meta?.durationMs || 12000) / 1000) * fps));
          const frame = Math.max(0, Math.min(durationInFrames - 1, Math.round(Math.max(0, timeSec) * fps)));
          if (projectChanged || lastFrameRef.current !== frame) {
            lastFrameRef.current = frame;
            try {
              playerRef.current.seekTo(frame);
            } catch {
              // player may be mid-mount on first tick
            }
          }
        }
      },
    });
  }, [register]);

  return <StageEmbedApp project={state.project} mode={state.mode} timeSec={0} playerRef={playerRef} />;
};
