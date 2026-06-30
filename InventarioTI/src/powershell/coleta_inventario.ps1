# Coleta de inventario - retorna JSON no mesmo formato esperado pelo Python 
# PowerShell - coleta dos dados, de forma bruta (sem nenhum tratamento)

$ErrorActionPreference = 'SilentlyContinue'  
        
# Teste de permissao e disponibilidade da maquina
try {
    $null = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop
    } catch {
    # Se falhar aqui, o script para e envia o prefixo ERRO_SESSAO para o Python capturar
    Write-Error "ERRO_SESSAO: $($_.Exception.Message)"
    exit
    }

# Comandos para coletar os dados
$info = @{
    CS = Get-CimInstance Win32_ComputerSystem
            
    OS = Get-CimInstance Win32_OperatingSystem
            
    BIOS = Get-CimInstance Win32_BIOS
        
    CSProduct = Get-CimInstance Win32_ComputerSystemProduct | Select-Object IdentifyingNumber

    Boot = Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-Diagnostics-Performance/Operational';ID=100} -MaxEvents 1
            
    CPU = Get-CimInstance Win32_Processor -OperationTimeoutSec 20
        
    GPU = Get-CimInstance Win32_VideoController | Select-Object Name, AdapterRAM
       
    Monitors_ID = Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorID | Select-Object InstanceName, ManufacturerName, UserFriendlyName, ProductCodeID, SerialNumberID

    Monitors_Size = Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorBasicDisplayParams | Select-Object InstanceName, MaxHorizontalImageSize, MaxVerticalImageSize

    RAM = Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity, Speed, SMBIOSMemoryType, MemoryType
            
    Volumes = Get-Volume | Select-Object DriveLetter, FileSystemLabel, Size, SizeRemaining, DriveType
            
    Disks = Get-PhysicalDisk | Select-Object FriendlyName, MediaType, Size

    Disk_C = Get-Partition -DriveLetter C -ErrorAction SilentlyContinue | Get-Disk -ErrorAction SilentlyContinue | Select-Object Number, FriendlyName, Model, BusType, Size
            
    Net = Get-NetAdapter | Where-Object {$_.Status -eq 'Up' -and $_.HardwareInterface -eq $true -and $_.Name -like '*Ethernet*'} | Select-Object Name, InterfaceDescription, MacAddress, LinkSpeed

    IP = Get-NetIPAddress -AddressFamily IPv4 | Where-Object {$_.IPAddress -notlike '169.*' -and $_.IPAddress -ne $null } | Select-Object InterfaceAlias, IPAddress -First 1
            
}

$info | ConvertTo-Json -Depth 6  