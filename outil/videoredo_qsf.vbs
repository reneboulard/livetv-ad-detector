' videoredo_qsf.vbs <source> <sortie> [profil]
' Répare un enregistrement avec VideoReDo, sans fenêtre : ouverture en mode
' QSF (Quick Stream Fix), puis enregistrement sous <sortie> (même format,
' sans réencodage).
' Sortie : lignes « P <pourcentage> », puis « INFO <rapport XML> » et
' « FIN <secondes> ». Erreur : « ERREUR ... » et code de sortie non nul.
Set A = WScript.Arguments
if A.Count < 2 then
  WScript.StdOut.WriteLine "ERREUR usage : videoredo_qsf.vbs <source> <sortie> [profil]"
  WScript.Quit 2
end if
Set S = WScript.CreateObject("VideoReDo6.VideoReDoSilent")
Set V = S.VRDInterface
V.ProgramSetAudioAlert(false)
if not V.FileOpen(A(0), true) then
  WScript.StdOut.WriteLine "ERREUR ouverture en mode QSF impossible"
  V.ProgramExit() : WScript.Quit 3
end if
profil = ""
if A.Count > 2 then profil = A(2)
t0 = Timer
if not V.FileSaveAs(A(1), profil) then
  WScript.StdOut.WriteLine "ERREUR lancement de l'enregistrement (profil " & profil & " ?)"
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
