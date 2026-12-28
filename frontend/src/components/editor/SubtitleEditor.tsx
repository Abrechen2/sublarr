/**
 * Full-featured CodeMirror subtitle editor with toolbar, validation, and save.
 *
 * Features:
 * - ASS/SRT syntax highlighting via custom tokenizers
 * - Undo/redo (CodeMirror history extension)
 * - Find & replace (CodeMirror search extension, Ctrl+H)
 * - Debounced validation (500ms after change)
 * - Save with backup + mtime conflict detection (Ctrl+S)
 * - Toolbar buttons and keyboard shortcuts
 * - Unsaved changes guard (beforeunload)
 */

import i18n from '@/i18n'
import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { VALIDATION_TONE_CLASSES, validationStatus } from './validationStatus'
import CodeMirror, { type ReactCodeMirrorRef } from '@uiw/react-codemirror'
import { keymap } from '@codemirror/view'
import { EditorView } from '@codemirror/view'
import { history, undo, redo, historyKeymap } from '@codemirror/commands'
import { search, searchKeymap, openSearchPanel } from '@codemirror/search'
import { defaultKeymap } from '@codemirror/commands'
import { assLanguage } from './lang-ass'
import { srtLanguage } from './lang-srt'
import { sublarrTheme } from './editor-theme'
import { useSaveSubtitle, useValidateSubtitle } from '@/hooks/useApi'
import { useEditorDraft } from '@/components/editor/useEditorDraft'
import { toast } from '@/components/shared/Toast'
import { ConfirmModal } from '@/components/shared/ConfirmModal'
import type { SubtitleValidation } from '@/lib/types'
import {
  Save, CheckCircle, Search, Undo2, Redo2,
  GitCompare, X, AlertTriangle, Loader2,
} from 'lucide-react'

interface SubtitleEditorProps {
  filePath: string
  initialContent: string
  format: 'ass' | 'srt'
  lastModified: number
  onSave?: (newMtime: number) => void
  onContentChange?: (text: string) => void
  onClose?: () => void
  onDiffView?: () => void
}

export function SubtitleEditor({
  filePath,
  initialContent,
  format,
  lastModified,
  onSave,
  onContentChange,
  onClose,
  onDiffView,
}: SubtitleEditorProps) {
  const { t: tText } = useTranslation('common')
  const { t } = useTranslation('editor')
  const [content, setContent] = useState(initialContent)
  const savedContent = useRef(initialContent)
  const [hasChanges, setHasChanges] = useState(false)
  const [validationResult, setValidationResult] = useState<SubtitleValidation | null>(null)
  const [isSaving, setIsSaving] = useState(false)
  const [isValidating, setIsValidating] = useState(false)
  const [currentMtime, setCurrentMtime] = useState(lastModified)
  const [showCloseConfirm, setShowCloseConfirm] = useState(false)

  const editorRef = useRef<ReactCodeMirrorRef>(null)
  const lastValidatedContent = useRef<string>('')
  const validationTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  const saveMutation = useSaveSubtitle()
  const validateMutation = useValidateSubtitle()

  // Language extension based on format
  const languageExtension = useMemo(
    () => (format === 'ass' ? assLanguage : srtLanguage),
    [format],
  )

  // Save handler
  const handleSave = useCallback(async () => {
    if (!hasChanges || isSaving) return

    setIsSaving(true)
    try {
      const result = await saveMutation.mutateAsync({
        filePath,
        content,
        lastModified: currentMtime,
      })
      savedContent.current = content
      setCurrentMtime(result.new_mtime)
      setHasChanges(false)
      onSave?.(result.new_mtime)
      toast(t('save_success'), 'success')
    } catch (err: unknown) {
      const axiosErr = err as { response?: { status?: number } }
      if (axiosErr.response?.status === 409) {
        toast(t('save_conflict'), 'error')
      } else {
        toast(t('save_failed'), 'error')
      }
    } finally {
      setIsSaving(false)
    }
  }, [hasChanges, isSaving, content, filePath, currentMtime, saveMutation, onSave])

  // Validate handler
  const runValidation = useCallback(async (text: string) => {
    if (text === lastValidatedContent.current) return

    setIsValidating(true)
    try {
      const result = await validateMutation.mutateAsync({
        content: text,
        format,
      })
      setValidationResult(result)
      lastValidatedContent.current = text
    } catch {
      setValidationResult({
        valid: false,
        error: i18n.t('common:texts.subtitleEditor.validationFailed'),
        warnings: [],
      })
    } finally {
      setIsValidating(false)
    }
  }, [validateMutation, format])

  // Debounced validation on content change
  useEffect(() => {
    if (!hasChanges && content === initialContent) return

    if (validationTimer.current) {
      clearTimeout(validationTimer.current)
    }

    validationTimer.current = setTimeout(() => {
      void runValidation(content)
    }, 500)

    return () => {
      if (validationTimer.current) {
        clearTimeout(validationTimer.current)
      }
    }
  }, [content, hasChanges, initialContent, runValidation])

  // Crash-recovery: mirror dirty edits into localStorage (debounced) so a
  // browser crash loses at most ~1s of typing. The modal offers the draft
  // for restore on the next open; a successful save clears it.
  useEditorDraft(filePath, content, currentMtime, hasChanges)

  // Unsaved changes guard
  useEffect(() => {
    const handler = (e: BeforeUnloadEvent) => {
      if (hasChanges) {
        e.preventDefault()
      }
    }

    if (hasChanges) {
      window.addEventListener('beforeunload', handler)
    }

    return () => {
      window.removeEventListener('beforeunload', handler)
    }
  }, [hasChanges])

  // Custom keymap for Ctrl+S
  const saveKeymap = useMemo(
    () =>
      keymap.of([
        {
          key: 'Mod-s',
          run: () => {
            void handleSave()
            return true
          },
        },
      ]),
    [handleSave],
  )

  // All extensions
  const extensions = useMemo(
    () => [
      languageExtension,
      history(),
      search(),
      keymap.of([...defaultKeymap, ...historyKeymap, ...searchKeymap]),
      saveKeymap,
      EditorView.lineWrapping,
    ],
    [languageExtension, saveKeymap],
  )

  // Editor change handler
  const handleChange = useCallback(
    (value: string) => {
      setContent(value)
      setHasChanges(value !== savedContent.current)
      onContentChange?.(value)
    },
    [onContentChange],
  )

  // Toolbar button handlers
  const handleUndo = useCallback(() => {
    const view = editorRef.current?.view
    if (view) undo(view)
  }, [])

  const handleRedo = useCallback(() => {
    const view = editorRef.current?.view
    if (view) redo(view)
  }, [])

  const handleFindReplace = useCallback(() => {
    const view = editorRef.current?.view
    if (view) openSearchPanel(view)
  }, [])

  const handleClose = useCallback(() => {
    if (hasChanges) {
      setShowCloseConfirm(true)
    } else {
      onClose?.()
    }
  }, [hasChanges, onClose])

  const handleValidateClick = useCallback(() => {
    void runValidation(content)
  }, [content, runValidation])

  // Line and character counts
  const lineCount = content.split('\n').length
  const charCount = content.length

  return (
    <div className="flex h-full flex-col">
      {/* Toolbar */}
      <div className="flex items-center gap-1 border-b border-slate-700 bg-slate-800/80 px-3 py-1.5">
        {/* Save */}
        <button
          onClick={() => void handleSave()}
          disabled={!hasChanges || isSaving}
          className="flex items-center gap-1.5 rounded px-2.5 py-1.5 text-sm font-medium
            text-teal-400 transition-colors hover:bg-slate-700
            disabled:cursor-not-allowed disabled:text-slate-500 disabled:hover:bg-transparent"
          title={t('save_title')}
        >
          {isSaving ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Save className="h-4 w-4" />
          )}
          {t('save_btn')}
        </button>

        <div className="mx-1 h-5 w-px bg-slate-700" />

        {/* Validate */}
        <button
          onClick={handleValidateClick}
          disabled={isValidating}
          className="flex items-center gap-1.5 rounded px-2.5 py-1.5 text-sm
            text-slate-300 transition-colors hover:bg-slate-700
            disabled:cursor-not-allowed disabled:text-slate-500"
          title={t('validate_title')}
        >
          {isValidating ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <CheckCircle className="h-4 w-4" />
          )}
          {t('validate_btn')}
        </button>

        {/* Validation badge */}
        {validationResult && (
          <span
            className={`rounded px-2 py-0.5 text-xs font-medium ${
              VALIDATION_TONE_CLASSES[validationStatus(validationResult, t).tone].badge
            }`}
          >
            {validationStatus(validationResult, t).label}
          </span>
        )}

        <div className="mx-1 h-5 w-px bg-slate-700" />

        {/* Find & Replace */}
        <button
          onClick={handleFindReplace}
          className="flex items-center gap-1.5 rounded px-2.5 py-1.5 text-sm
            text-slate-300 transition-colors hover:bg-slate-700"
          title={t('find_replace_title')}
        >
          <Search className="h-4 w-4" />
          {t('find_btn')}
        </button>

        {/* Undo / Redo */}
        <button
          onClick={handleUndo}
          className="rounded p-1.5 text-slate-300 transition-colors hover:bg-slate-700"
          title={t('undo_title')}
        >
          <Undo2 className="h-4 w-4" />
        </button>
        <button
          onClick={handleRedo}
          className="rounded p-1.5 text-slate-300 transition-colors hover:bg-slate-700"
          title={t('redo_title')}
        >
          <Redo2 className="h-4 w-4" />
        </button>

        <div className="flex-1" />

        {/* Diff View */}
        {onDiffView && (
          <button
            onClick={onDiffView}
            className="flex items-center gap-1.5 rounded px-2.5 py-1.5 text-sm
              text-slate-300 transition-colors hover:bg-slate-700"
            title={t('compare_title')}
          >
            <GitCompare className="h-4 w-4" />
            {t('diff_btn')}
          </button>
        )}

        {/* Close */}
        {onClose && (
          <button
            onClick={handleClose}
            className="rounded p-1.5 text-slate-400 transition-colors hover:bg-slate-700 hover:text-slate-200"
            title={t('close_title')}
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      {/* Editor */}
      <div className="min-h-0 flex-1">
        <CodeMirror
          ref={editorRef}
          value={initialContent}
          onChange={handleChange}
          extensions={extensions}
          theme={sublarrTheme}
          basicSetup={{
            lineNumbers: true,
            foldGutter: true,
            highlightActiveLine: true,
            bracketMatching: false,
            autocompletion: false,
          }}
          className="h-full [&_.cm-editor]:h-full"
        />
      </div>

      {/* Status bar */}
      <div className="flex items-center gap-3 border-t border-slate-700 bg-slate-800/80 px-3 py-1">
        {/* Format badge */}
        <span className="rounded bg-slate-700 px-1.5 py-0.5 text-xs font-medium uppercase text-slate-300">
          {format}
        </span>

        {/* Line / char counts */}
        <span className="text-xs text-slate-500">
          {tText('texts.subtitleEditor.stats', { lines: lineCount, chars: charCount.toLocaleString() })}
        </span>

        {/* Validation status */}
        {isValidating && (
          <span className="flex items-center gap-1 text-xs text-slate-500">
            <Loader2 className="h-3 w-3 animate-spin" />
            {t('validating')}
          </span>
        )}
        {!isValidating && validationResult && (
          <span
            className={`text-xs ${
              VALIDATION_TONE_CLASSES[validationStatus(validationResult, t).tone].text
            }`}
          >
            {validationStatus(validationResult, t).tone === 'warn'
              ? t('valid_with_warnings')
              : validationResult.valid
                ? t('valid')
                : t('invalid')}
          </span>
        )}

        <div className="flex-1" />

        {/* Unsaved changes indicator */}
        {hasChanges && (
          <span className="flex items-center gap-1 text-xs text-amber-400">
            <AlertTriangle className="h-3 w-3" />
            {t('unsaved_changes')}
          </span>
        )}
      </div>
      <ConfirmModal
        open={showCloseConfirm}
        title={t('unsaved_title')}
        message={t('unsaved_message')}
        confirmLabel={t('unsaved_confirm')}
        onConfirm={() => { setShowCloseConfirm(false); onClose?.() }}
        onCancel={() => setShowCloseConfirm(false)}
      />
    </div>
  )
}
