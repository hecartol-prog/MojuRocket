export default function SupplierLoading() {
  return (
    <div className="min-h-screen bg-slate-950 p-6 md:p-8 animate-pulse space-y-6 max-w-7xl mx-auto">
      <div className="flex justify-between items-center pb-6 border-b border-slate-800">
        <div className="h-8 bg-slate-800 rounded w-52"></div>
        <div className="h-9 bg-slate-800 rounded w-28"></div>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
        <div className="h-28 bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
          <div className="h-4 bg-slate-800 rounded w-20"></div>
          <div className="h-7 bg-slate-800 rounded w-12"></div>
        </div>
        <div className="h-28 bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
          <div className="h-4 bg-slate-800 rounded w-28"></div>
          <div className="h-7 bg-slate-800 rounded w-16"></div>
        </div>
        <div className="h-28 bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
          <div className="h-4 bg-slate-800 rounded w-24"></div>
          <div className="h-7 bg-slate-800 rounded w-14"></div>
        </div>
        <div className="h-28 bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
          <div className="h-4 bg-slate-800 rounded w-24"></div>
          <div className="h-7 bg-slate-800 rounded w-16"></div>
        </div>
      </div>
      <div className="h-80 bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-4">
        <div className="h-5 bg-slate-800 rounded w-36"></div>
        <div className="space-y-3 pt-4">
          <div className="h-14 bg-slate-950/60 rounded-lg"></div>
          <div className="h-14 bg-slate-950/60 rounded-lg"></div>
        </div>
      </div>
    </div>
  );
}
