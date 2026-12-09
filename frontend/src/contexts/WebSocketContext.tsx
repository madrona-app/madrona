import React, { createContext, useContext, useEffect, useState, useCallback, useRef } from 'react';
import { io, Socket } from 'socket.io-client';
import { useAuth } from '../hooks/useAuth';
import type {
  WebSocketEvent,
  EventHandler,
} from '../types/websocket';
import { logger } from '../lib/logger';

// Re-export types for convenience
export type {
  RunStartedEvent,
  RunProgressEvent,
  RunCompletedEvent,
  RunFailedEvent,
  JobStatusEvent,
  NotificationEvent,
  WebSocketEvent,
  EventHandler,
} from '../types/websocket';

/**
 * WebSocket context value
 */
interface WebSocketContextValue {
  /** Whether the socket is connected */
  isConnected: boolean;
  /** Whether it should be connected and hasn't been for a while: worth telling people */
  connectionLost: boolean;
  /** Subscribe to run updates for a specific run */
  subscribeToRun: (runId: string) => void;
  /** Unsubscribe from run updates */
  unsubscribeFromRun: (runId: string) => void;
  /** Subscribe to pipeline updates */
  subscribeToPipeline: (pipelineId: string) => void;
  /** Unsubscribe from pipeline updates */
  unsubscribeFromPipeline: (pipelineId: string) => void;
  /** Add event listener */
  on: <T extends WebSocketEvent>(event: string, handler: EventHandler<T>) => () => void;
  /** Remove event listener */
  off: (event: string, handler: EventHandler<unknown>) => void;
}

const WebSocketContext = createContext<WebSocketContextValue | null>(null);

/** How long to be without a connection before people are told it is lost. */
const LOST_AFTER_MS = 5000;
/** How long after the server ends or refuses a connection to ask again. */
const ASK_AGAIN_MS = 15000;

/**
 * WebSocket Provider - Manages Socket.IO connection with authentication
 */
export const WebSocketProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, activeOrganizationId } = useAuth();
  const [isConnected, setIsConnected] = useState(false);
  const [connectionLost, setConnectionLost] = useState(false);
  const socketRef = useRef<Socket | null>(null);
  const eventHandlersRef = useRef<Map<string, Set<EventHandler<unknown>>>>(new Map());

  // Connect when authenticated
  useEffect(() => {
    if (!isAuthenticated || !activeOrganizationId) {
      // Disconnect if not authenticated
      if (socketRef.current) {
        socketRef.current.disconnect();
        socketRef.current = null;
        setIsConnected(false);
      }
      return;
    }

    // Create socket connection with credentials (cookies). It is on the page's
    // own address, whatever that is: nginx passes /socket.io/ on to the
    // backend, and in development the vite proxy does.
    const socket = io(window.location.origin, {
      withCredentials: true,
      transports: ['websocket', 'polling'],
      // Without this, polling is never tried where a network blocks websockets.
      tryAllTransports: true,
      autoConnect: true,
    });

    socketRef.current = socket;

    // Connecting takes a moment, as does coming back from a blip: neither is
    // worth alarming anyone about.
    let lost: number | undefined;
    let again: number | undefined;
    const waiting = () => {
      setIsConnected(false);
      lost ??= window.setTimeout(() => setConnectionLost(true), LOST_AFTER_MS);
      // Socket.IO reconnects by itself, unless the server ended or refused it.
      if (!socket.active) {
        window.clearTimeout(again);
        again = window.setTimeout(() => socket.connect(), ASK_AGAIN_MS);
      }
    };
    const stopWaiting = () => {
      window.clearTimeout(lost);
      window.clearTimeout(again);
      lost = again = undefined;
      setConnectionLost(false);
    };

    // Connection event handlers
    socket.on('connect', () => {
      stopWaiting();
      setIsConnected(true);
    });

    socket.on('disconnect', waiting);

    socket.on('connect_error', (error) => {
      logger.error('[WebSocket] Connection error:', error.message);
      waiting();
    });

    socket.on('connected', () => {
      // Server-side confirmation of connection
    });

    // Forward all run/job/notification events to registered handlers
    const forwardEvent = (eventName: string) => {
      socket.on(eventName, (data: unknown) => {
        const handlers = eventHandlersRef.current.get(eventName);
        if (handlers) {
          handlers.forEach((handler) => handler(data));
        }
      });
    };

    // Register event forwarding for all event types
    forwardEvent('run:started');
    forwardEvent('run:progress');
    forwardEvent('run:completed');
    forwardEvent('run:failed');
    forwardEvent('job:status');
    forwardEvent('notification');

    // Cleanup on unmount or when auth changes
    return () => {
      // First, so that hanging up isn't taken for being cut off.
      socket.off('disconnect', waiting);
      socket.disconnect();
      stopWaiting();
      socketRef.current = null;
      setIsConnected(false);
    };
  }, [isAuthenticated, activeOrganizationId]);

  /**
   * Subscribe to updates for a specific run
   */
  const subscribeToRun = useCallback((runId: string) => {
    if (socketRef.current?.connected) {
      socketRef.current.emit('subscribe:run', { run_id: runId });
    }
  }, []);

  /**
   * Unsubscribe from updates for a specific run
   */
  const unsubscribeFromRun = useCallback((runId: string) => {
    if (socketRef.current?.connected) {
      socketRef.current.emit('unsubscribe:run', { run_id: runId });
    }
  }, []);

  /**
   * Subscribe to updates for a specific pipeline
   */
  const subscribeToPipeline = useCallback((pipelineId: string) => {
    if (socketRef.current?.connected) {
      socketRef.current.emit('subscribe:pipeline', { pipeline_id: pipelineId });
    }
  }, []);

  /**
   * Unsubscribe from updates for a specific pipeline
   */
  const unsubscribeFromPipeline = useCallback((pipelineId: string) => {
    if (socketRef.current?.connected) {
      socketRef.current.emit('unsubscribe:pipeline', { pipeline_id: pipelineId });
    }
  }, []);

  /**
   * Add an event listener for a specific event type
   */
  const on = useCallback(<T extends WebSocketEvent>(
    event: string,
    handler: EventHandler<T>
  ): (() => void) => {
    if (!eventHandlersRef.current.has(event)) {
      eventHandlersRef.current.set(event, new Set());
    }
    eventHandlersRef.current.get(event)!.add(handler as EventHandler<unknown>);

    // Return cleanup function
    return () => {
      eventHandlersRef.current.get(event)?.delete(handler as EventHandler<unknown>);
    };
  }, []);

  /**
   * Remove an event listener
   */
  const off = useCallback((event: string, handler: EventHandler<unknown>) => {
    eventHandlersRef.current.get(event)?.delete(handler);
  }, []);

  const value: WebSocketContextValue = {
    isConnected,
    connectionLost,
    subscribeToRun,
    unsubscribeFromRun,
    subscribeToPipeline,
    unsubscribeFromPipeline,
    on,
    off,
  };

  return (
    <WebSocketContext.Provider value={value}>
      {children}
    </WebSocketContext.Provider>
  );
};

/**
 * Hook to access WebSocket context
 */
export function useWebSocket(): WebSocketContextValue {
  const context = useContext(WebSocketContext);
  if (!context) {
    throw new Error('useWebSocket must be used within a WebSocketProvider');
  }
  return context;
}
