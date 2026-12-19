; Tiny 32-bit bootstrap for WOW64. No CRT and no launcher-overlay parsing.
; The customized Crinkler resolver enters with EAX=0 and
; EBX=PEB.ProcessParameters. The conventional linked image is only a resource
; staging template and is never executed.
.386
.model flat, stdcall
option casemap:none
ASSUME FS:NOTHING

EXTERN _imp__ExitProcess@4:DWORD
EXTERN _imp__GetTempPathW@8:DWORD
EXTERN _imp__WaitForSingleObject@8:DWORD
EXTERN _imp__CreateProcessW@40:DWORD
ifdef ONEKB_CONSOLE_BOOTSTRAP
EXTERN _imp__GetExitCodeProcess@8:DWORD
endif
EXTERN _imp__URLDownloadToCacheFileW@24:DWORD
includelib kernel32.lib
includelib urlmon.lib

INFINITE equ -1
; Choose the BSS capacity for packed size, not a larger Windows path limit.
ifdef ONEKB_CONSOLE_BOOTSTRAP
MAX_TEMP_PATH_CHARS equ 131072
else
MAX_TEMP_PATH_CHARS equ 32767
endif
; PROCESS_INFORMATION and STARTUPINFOW deliberately alias. The latter remains
; zero initialized: current Windows accepts cb=0, saving its initialization.
SCRATCH_BYTES equ 68

; Separate data hunks let Crinkler choose their compressed ordering.
URLDATA SEGMENT BYTE PUBLIC 'DATA'
include runtime-url.inc
aUrl dw ONEKB_RUNTIME_URL_WIDE,0
URLDATA ENDS

BOOTBSS SEGMENT DWORD PUBLIC 'BSS'
; /OVERRIDEALIGNMENTS sets a virtual offset chosen for address compression.
; Recovery reuses the path buffer; neither path can reach processScratch.
rootPath_align9_256 dw MAX_TEMP_PATH_CHARS+1 dup(?)
processScratch dw SCRATCH_BYTES/2 dup(?)
BOOTBSS ENDS

.code
BootstrapEntry PROC
    mov edi,offset rootPath_align9_256
    xchg eax,ebp                   ; preserve a one-byte source of zero
    push edi
    push MAX_TEMP_PATH_CHARS
    call dword ptr [_imp__GetTempPathW@8]
    mov byte ptr [edi+eax*2],'r'   ; high byte and terminator are zero in BSS
    mov esi,offset processScratch

tryStart:
    push esi                       ; PROCESS_INFORMATION
    push esi                       ; zeroed STARTUPINFOW, aliased intentionally
    push ebp
    push ebp
    push ebp
ifdef ONEKB_CONSOLE_BOOTSTRAP
    push 1                         ; inherit console handles
else
    push ebp
endif
    push ebp
    push ebp
    push dword ptr [ebx+44h]       ; ProcessParameters.CommandLine.Buffer
    push edi
    call dword ptr [_imp__CreateProcessW@40]
    test eax,eax
    jnz launched

    ; dwXSize is ignored without STARTF_USESIZE and outside PROCESS_INFORMATION.
    ; 00 -> FF (even parity) -> FE (odd parity).
    dec byte ptr [esi+24]
    jpo failed
    push ebp
    push ebp
    push MAX_TEMP_PATH_CHARS
    push edi
    push offset aUrl
    push ebp
    call dword ptr [_imp__URLDownloadToCacheFileW@24]
    jmp tryStart

ifndef ONEKB_CONSOLE_BOOTSTRAP
failed:
    inc ebp                        ; GUI failure status; success retains zero
endif
launched:
ifdef ONEKB_CONSOLE_BOOTSTRAP
    push eax                       ; nonzero fallback if exit query fails
    push INFINITE
    push dword ptr [esi]
    call dword ptr [_imp__WaitForSingleObject@8]
    push esp                       ; write directly into ExitProcess argument
    push dword ptr [esi]
    call dword ptr [_imp__GetExitCodeProcess@8]
    jmp exitProcess
failed:
    inc eax                        ; both failed CreateProcess calls return zero
    push eax
endif
exitProcess:
    ; RET only exits this thread; URLMon/WinINet threads can keep us alive.
ifndef ONEKB_CONSOLE_BOOTSTRAP
    push ebp
endif
    call dword ptr [_imp__ExitProcess@4]
BootstrapEntry ENDP

END BootstrapEntry
