import React, { useState, useEffect } from 'react';
import { API_BASE_URL } from '../config';

export type BackendStatus = 'checking' | 'spinning_up' | 'active' | 'error';

interface BackendNotifierProps {
  onStatusChange?: (status: BackendStatus) => void;
}

export default function BackendStatusToast({ onStatusChange }: BackendNotifierProps) {
  const [status, setStatus] = useState<BackendStatus>('checking');
  const [visible, setVisible] = useState<boolean>(false);
  const [isExiting, setIsExiting] = useState<boolean>(false);
  const [dots, setDots] = useState<string>('');

  useEffect(() => {
    if (status !== 'spinning_up' && status !== 'checking') return;
    const interval = setInterval(() => {
      setDots(prev => (prev.length >= 3 ? '' : prev + '.'));
    }, 400);
    return () => clearInterval(interval);
  }, [status]);

  const pingBackend = async () => {
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 6000);
      
      const res = await fetch(`${API_BASE_URL}/health`, { signal: controller.signal });
      clearTimeout(timeoutId);

      if (res.ok) {
        setStatus(prev => {
          if (prev === 'spinning_up' || prev === 'checking') {
            setVisible(true);
            setIsExiting(false);
            // Trigger smooth fade out after 3.2s
            setTimeout(() => {
              setIsExiting(true);
              // Unmount after fade out animation finishes (600ms)
              setTimeout(() => {
                setVisible(false);
                setIsExiting(false);
              }, 600);
            }, 3200);
          }
          return 'active';
        });
        if (onStatusChange) onStatusChange('active');
        return true;
      } else {
        throw new Error('Not ready');
      }
    } catch {
      setStatus('spinning_up');
      setVisible(true);
      setIsExiting(false);
      if (onStatusChange) onStatusChange('spinning_up');
      return false;
    }
  };

  useEffect(() => {
    let polling = true;
    let timer: ReturnType<typeof setTimeout>;

    const checkLoop = async () => {
      const isReady = await pingBackend();
      if (!isReady && polling) {
        timer = setTimeout(checkLoop, 3500);
      }
    };

    checkLoop();

    return () => {
      polling = false;
      if (timer) clearTimeout(timer);
    };
  }, []);

  if (!visible) return null;

  return (
    <div 
      className="backend-status-toast-wrapper"
      style={{
        position: 'fixed',
        top: '24px',
        right: '28px',
        zIndex: 9999,
        animation: isExiting 
          ? 'statusToastFadeOut 0.6s cubic-bezier(0.16, 1, 0.3, 1) forwards' 
          : 'statusToastSlideIn 0.45s cubic-bezier(0.16, 1, 0.3, 1)',
        pointerEvents: isExiting ? 'none' : 'auto'
      }}
    >
      {/* Siri Ambient Liquid Breathing Aura Glow */}
      <div 
        style={{
          position: 'absolute',
          inset: '-6px',
          borderRadius: '30px',
          background: 'linear-gradient(135deg, oklch(95% 0.12 330), oklch(75% 0.22 350), oklch(70% 0.20 285), oklch(65% 0.22 220))',
          animation: 'siriAuraBreathe 4.5s ease-in-out infinite',
          pointerEvents: 'none',
          zIndex: 0
        }}
      />

      {/* Outer Siri Gradient Border Wrapper */}
      <div
        style={{
          position: 'relative',
          padding: '1.5px',
          borderRadius: '24px',
          background: 'linear-gradient(135deg, oklch(95% 0.12 330), oklch(75% 0.22 350), oklch(70% 0.20 285), oklch(65% 0.22 220))',
          boxShadow: '0 20px 50px rgba(0, 0, 0, 0.45)',
          zIndex: 1,
          fontFamily: "-apple-system, BlinkMacSystemFont, 'SF Pro Display', 'SF Pro Text', 'Inter', sans-serif"
        }}
      >
        {/* Solid Theme Surface (Pure Black in Dark Mode / Pure White in Light Mode) */}
        <div
          className="toast-inner-surface"
          style={{
            display: 'flex',
            flexDirection: 'column',
            gap: '3px',
            padding: '14px 26px',
            borderRadius: '22.5px',
            backgroundColor: 'var(--color-surface-base, #0a0a0c)'
          }}
        >
          <div 
            style={{ 
              fontSize: '14px',
              fontWeight: 600, 
              letterSpacing: '-0.01em',
              color: 'var(--color-text-primary, #ffffff)'
            }}
          >
            {status === 'active' ? 'Backend Active' : `Backend Spinning Up${dots}`}
          </div>
          
          <div 
            style={{ 
              fontSize: '12px', 
              fontWeight: 450,
              color: 'var(--color-text-secondary, rgba(255, 255, 255, 0.72))',
              letterSpacing: '-0.005em'
            }}
          >
            {status === 'active' 
              ? 'Connected to Render cloud engine' 
              : 'Waking up cloud server (Render cold start)'}
          </div>
        </div>
      </div>
    </div>
  );
}
