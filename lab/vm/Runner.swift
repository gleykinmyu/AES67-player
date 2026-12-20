import Foundation
import Virtualization
func url(_ path:String) -> URL { URL(fileURLWithPath:path) }
final class Delegate:NSObject, VZVirtualMachineDelegate {
    func guestDidStop(_ virtualMachine:VZVirtualMachine){ exit(0) }
    func virtualMachine(_ virtualMachine:VZVirtualMachine,didStopWithError error:Error){ print(error);exit(1) }
}
let cfg=VZVirtualMachineConfiguration()
cfg.cpuCount=2
cfg.memorySize=2304*1024*1024
let rescue = CommandLine.arguments.last=="rescue"
let nvram = rescue ? "rescue.efi" : "efi"
let efi=VZEFIBootLoader()
if FileManager.default.fileExists(atPath:nvram) {
    efi.variableStore=VZEFIVariableStore(url:url(nvram))
} else { efi.variableStore=try VZEFIVariableStore(creatingVariableStoreAt:url(nvram)) }
if rescue || CommandLine.arguments.last=="direct" {
    let linux=VZLinuxBootLoader(kernelURL:url("vmlinuz"))
    linux.initialRamdiskURL=url("initrd.img")
    linux.commandLine="root=/dev/vda1 ro rootwait console=hvc0 systemd.show_status=yes fsck.mode=force fsck.repair=yes" + (rescue ? " systemd.unit=bench.service fstab=no" : "")
    cfg.bootLoader=linux
} else { cfg.bootLoader=efi }
cfg.entropyDevices=[VZVirtioEntropyDeviceConfiguration()]
let disk=try VZDiskImageStorageDeviceAttachment(url:url("disk.raw"),readOnly:false,cachingMode:.uncached,synchronizationMode:.full)
let seed=try VZDiskImageStorageDeviceAttachment(url:url("seed.iso"),readOnly:true)
cfg.storageDevices=[VZVirtioBlockDeviceConfiguration(attachment:disk),VZVirtioBlockDeviceConfiguration(attachment:seed)]
if rescue {
    let extra=try VZDiskImageStorageDeviceAttachment(url:url("rescue.raw"),readOnly:false)
    cfg.storageDevices[0]=VZVirtioBlockDeviceConfiguration(attachment:extra)
}
let io=VZVirtioConsoleDeviceSerialPortConfiguration()
io.attachment=VZFileHandleSerialPortAttachment(fileHandleForReading:nil,fileHandleForWriting:FileHandle.standardOutput)
cfg.serialPorts=[io]
let fs=VZVirtioFileSystemDeviceConfiguration(tag:"exchange")
fs.share=VZSingleDirectoryShare(directory:VZSharedDirectory(url:url("exchange"),readOnly:false))
cfg.directorySharingDevices=[fs]
if CommandLine.arguments.last=="provision" {
    let nic=VZVirtioNetworkDeviceConfiguration()
    nic.attachment=VZNATNetworkDeviceAttachment()
    cfg.networkDevices=[nic]
}
try cfg.validate()
let vm=VZVirtualMachine(configuration:cfg)
let delegate=Delegate()
vm.delegate=delegate
let timer=DispatchSource.makeTimerSource(queue:.main)
timer.schedule(deadline:.now()+2,repeating:2)
var requested=false
timer.setEventHandler {
    if !requested && FileManager.default.fileExists(atPath:"shutdown") && vm.canRequestStop {
        requested=true
        try? vm.requestStop()
    }
    if FileManager.default.fileExists(atPath:"force-stop") && vm.canStop {
        vm.stop { _ in exit(2) }
    }
    if vm.state == .stopped { exit(0) }
}
timer.resume()
vm.start { result in
    if case .failure(let error)=result {print(error);exit(1)}
}
dispatchMain()
