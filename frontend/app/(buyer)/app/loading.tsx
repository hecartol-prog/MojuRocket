export default function BuyerLoading() {
  return (
    <div className="min-h-screen bg-slate-950 p-6 md:p-8 animate-pulse space-y-6 max-w-7xl mx-auto">
      <div className="flex justify-between items-center pb-6 border-b border-slate-800">
        <div className="h-8 bg-slate-800 rounded w-48"></div>
        <div className="h-9 bg-slate-800 rounded w-32"></div>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="h-32 bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
          <div className="h-4 bg-slate-800 rounded w-24"></div>
          <div className="h-8 bg-slate-800 rounded w-16"></div>
        </div>
        <div className="h-32 bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
          <div className="h-4 bg-slate-800 rounded w-28"></div>
          <div className="h-8 bg-slate-800 rounded w-20"></div>
        </div>
        <div className="h-32 bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
          <div className="h-4 bg-slate-800 rounded w-32"></div>
          <div className="h-8 bg-slate-800 rounded w-24"></div>
        </div>
      </div>
      <div className="h-96 bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-4">
        <div className="h-5 bg-slate-800 rounded w-40"></div>
        <div className="space-y-3 pt-4">
          <div className="h-12 bg-slate-950/60 rounded-lg"></div>
          <div className="h-12 bg-slate-950/60 rounded-lg"></div>
          <div className="h-12 bg-slate-950/60 rounded-lg"></div>
        </div>
      </div>
    </div>
  );
}
