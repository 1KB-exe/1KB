#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <urlmon.h>
#include <shlobj.h>
#include "Config.h"
#pragma comment(lib,"kernel32.lib")
#pragma comment(lib,"urlmon.lib")
#pragma comment(lib,"shell32.lib")

extern "C" void* __cdecl memset(void* destination,int value,size_t count){volatile unsigned char* out=(volatile unsigned char*)destination;while(count--)*out++=(unsigned char)value;return destination;}

static bool ValidateRuntimeStructure(const wchar_t* path){
    HANDLE file=CreateFileW(path,GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_DELETE,nullptr,OPEN_EXISTING,FILE_FLAG_SEQUENTIAL_SCAN,nullptr);if(file==INVALID_HANDLE_VALUE)return false;
    IMAGE_DOS_HEADER dos{};IMAGE_FILE_HEADER header{};IMAGE_OPTIONAL_HEADER32 optional{};LARGE_INTEGER size{},position{};DWORD read=0,signature=0;
    bool ok=GetFileSizeEx(file,&size)&&size.QuadPart>sizeof(dos)&&ReadFile(file,&dos,sizeof(dos),&read,nullptr)&&read==sizeof(dos)&&dos.e_magic==IMAGE_DOS_SIGNATURE&&dos.e_lfanew>=sizeof(dos)&&dos.e_lfanew<=size.QuadPart-(LONGLONG)(4+sizeof(header)+sizeof(optional));
    if(ok){position.QuadPart=dos.e_lfanew;ok=SetFilePointerEx(file,position,nullptr,FILE_BEGIN)&&ReadFile(file,&signature,4,&read,nullptr)&&read==4&&signature==IMAGE_NT_SIGNATURE&&ReadFile(file,&header,sizeof(header),&read,nullptr)&&read==sizeof(header)&&header.Machine==IMAGE_FILE_MACHINE_I386&&header.NumberOfSections&&header.NumberOfSections<=96&&header.SizeOfOptionalHeader>=sizeof(optional)&&ReadFile(file,&optional,sizeof(optional),&read,nullptr)&&read==sizeof(optional)&&optional.Magic==IMAGE_NT_OPTIONAL_HDR32_MAGIC&&optional.SizeOfImage&&optional.SizeOfHeaders&&(optional.Subsystem==IMAGE_SUBSYSTEM_WINDOWS_GUI||optional.Subsystem==IMAGE_SUBSYSTEM_WINDOWS_CUI);}
    if(ok){position.QuadPart=dos.e_lfanew+4+sizeof(header)+header.SizeOfOptionalHeader;ok=SetFilePointerEx(file,position,nullptr,FILE_BEGIN)!=FALSE;for(WORD i=0;i<header.NumberOfSections&&ok;++i){IMAGE_SECTION_HEADER section{};ok=ReadFile(file,&section,sizeof(section),&read,nullptr)&&read==sizeof(section)&&(!section.SizeOfRawData||(section.PointerToRawData>0&&(unsigned long long)section.PointerToRawData+section.SizeOfRawData<=(unsigned long long)size.QuadPart));}}
    CloseHandle(file);return ok;
}
static bool LocalPaths(wchar_t* directory,wchar_t* runtime){DWORD length=GetEnvironmentVariableW(L"LOCALAPPDATA",directory,32768);if(!length||length>=32768){if(FAILED(SHGetFolderPathW(nullptr,CSIDL_LOCAL_APPDATA|CSIDL_FLAG_CREATE,nullptr,SHGFP_TYPE_CURRENT,directory)))return false;length=lstrlenW(directory);}if(length+22>=32768)return false;lstrcatW(directory,L"\\1KB");lstrcpyW(runtime,directory);lstrcatW(runtime,L"\\1KB-runtime.exe");return true;}
static bool InstallRuntime(const wchar_t* directory,const wchar_t* runtime){
    if(!CreateDirectoryW(directory,nullptr)&&GetLastError()!=ERROR_ALREADY_EXISTS)return false;
    wchar_t downloaded[32768]{};bool ok=SUCCEEDED(URLDownloadToCacheFileW(nullptr,LauncherRuntimeDownloadUrl,downloaded,32768,0,nullptr))&&ValidateRuntimeStructure(downloaded);wchar_t staged[32768]{};
    if(ok){wsprintfW(staged,L"%s\\runtime-install-%lu.tmp",directory,GetCurrentProcessId());DeleteFileW(staged);ok=CopyFileW(downloaded,staged,FALSE)!=FALSE;}
    if(ok){HANDLE file=CreateFileW(staged,GENERIC_READ|GENERIC_WRITE,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL|FILE_FLAG_WRITE_THROUGH,nullptr);ok=file!=INVALID_HANDLE_VALUE;if(ok){ok=FlushFileBuffers(file)!=FALSE;CloseHandle(file);}ok=ok&&ValidateRuntimeStructure(staged);}
    if(ok)ok=MoveFileExW(staged,runtime,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)!=FALSE;
    if(staged[0])DeleteFileW(staged);if(downloaded[0])DeleteFileW(downloaded);return ok&&ValidateRuntimeStructure(runtime);
}
extern "C" void WINAPI ConventionalEntry(){
    wchar_t directory[32768],runtime[32768];bool valid=LocalPaths(directory,runtime)&&ValidateRuntimeStructure(runtime);HANDLE mutex=nullptr;
    if(!valid){mutex=CreateMutexW(nullptr,FALSE,L"Local\\OneKBConventionalRuntimeInstall");if(mutex){DWORD lock=WaitForSingleObject(mutex,INFINITE);if(lock==WAIT_OBJECT_0||lock==WAIT_ABANDONED){valid=ValidateRuntimeStructure(runtime)||InstallRuntime(directory,runtime);ReleaseMutex(mutex);}}if(mutex)CloseHandle(mutex);}
    DWORD result=1;if(valid){STARTUPINFOW startup{};startup.cb=sizeof(startup);PROCESS_INFORMATION process{};BOOL started=CreateProcessW(runtime,GetCommandLineW(),nullptr,nullptr,
#ifdef ONEKB_CONSOLE_BOOTSTRAP
TRUE,
#else
FALSE,
#endif
0,nullptr,nullptr,&startup,&process);if(started){CloseHandle(process.hThread);
#ifdef ONEKB_CONSOLE_BOOTSTRAP
WaitForSingleObject(process.hProcess,INFINITE);GetExitCodeProcess(process.hProcess,&result);
#else
result=0;
#endif
CloseHandle(process.hProcess);}}ExitProcess(result);
}
