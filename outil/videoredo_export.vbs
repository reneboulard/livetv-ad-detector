' videoredo_export.vbs <projet.VPrj> <sortie> <profil>
' Exporte un projet VideoReDo sans fenêtre (rendu intelligent).
' Sortie : lignes « P <pourcentage> » pendant l'export, puis « FIN <secondes> ».
' Sans argument de projet : « PROFIL <nom> » pour chaque profil d'exportation.
Set A = WScript.Arguments
Set S = WScript.CreateObject("VideoReDo6.VideoReDoSilent")
Set V = S.VRDInterface
V.ProgramSetAudioAlert(false)
if A.Count = 0 then
  for i = 0 to V.ProfilesGetCount() - 1
    if not V.ProfilesGetProfileIsAdScan(i) then WScript.StdOut.WriteLine "PROFIL " & V.ProfilesGetProfileName(i)
  next
  V.ProgramExit() : WScript.Quit 0
end if
if not V.FileOpen(A(0), false) then
  WScript.StdOut.WriteLine "ERREUR ouverture du projet"
  V.ProgramExit() : WScript.Quit 3
end if
t0 = Timer
if not V.FileSaveAs(A(1), A(2)) then
  WScript.StdOut.WriteLine "ERREUR lancement de l'export (profil " & A(2) & " ?)"
  V.ProgramExit() : WScript.Quit 4
end if
while V.OutputGetState() <> 0
  WScript.StdOut.WriteLine "P " & Int(V.OutputGetPercentComplete())
  WScript.Sleep 1000
wend
info = ""
on error resume next
info = V.OutputGetCompletedInfo()
on error goto 0
WScript.StdOut.WriteLine "INFO " & Replace(Replace(info, vbCr, ""), vbLf, " ")
WScript.StdOut.WriteLine "FIN " & Int(Timer - t0)
V.ProgramExit()
WScript.Quit 0
